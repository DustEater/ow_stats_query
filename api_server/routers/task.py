from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Request

from ..app_context import AppState
from .utils import get_app_state, require_account_ready, resolve_target, ResolvedTarget
from .stream import (
    _ENDPOINT_DISPATCH,
    _ENDPOINTS_NEED_ACCOUNT,
    _STAGE_PCT,
    _sse_progress,
    _sse_done,
    _sse_error,
)

logger = logging.getLogger("ow_api_server.task")
router = APIRouter(prefix="/api/task", tags=["task"])


@dataclass
class TaskState:
    task_id: str
    status: str = "pending"
    progress_pct: float = 0.0
    stage: str = ""
    result: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    error_code: int = 0
    created_at: float = field(default_factory=lambda: time.time())
    started_at: Optional[float] = None
    completed_at: Optional[float] = None


_TASKS: Dict[str, TaskState] = {}
_TASK_TTL_SECONDS = 300


def _cleanup_expired_tasks():
    now = time.time()
    expired = [tid for tid, task in _TASKS.items() if now - task.created_at > _TASK_TTL_SECONDS]
    for tid in expired:
        del _TASKS[tid]
        logger.info("Task %s expired and cleaned up", tid)


async def _update_progress(task_id: str, stage: str):
    if task_id not in _TASKS:
        return
    pct = _STAGE_PCT.get(stage, 50.0)
    _TASKS[task_id].progress_pct = pct
    _TASKS[task_id].stage = stage
    _TASKS[task_id].status = "running"


async def _run_task(task_id: str, endpoint: str, params: Dict[str, Any], state: AppState):
    try:
        _TASKS[task_id].started_at = time.time()
        await _update_progress(task_id, "启动查询")

        handler = _ENDPOINT_DISPATCH.get(endpoint)
        if handler is None:
            raise HTTPException(status_code=400, detail=f"未知的 endpoint: {endpoint}")

        need_account = endpoint in _ENDPOINTS_NEED_ACCOUNT

        async def _send(chunk: bytes) -> None:
            try:
                payload = chunk.decode("utf-8")
                if "progress" in payload:
                    data_start = payload.find("{")
                    data_end = payload.rfind("}") + 1
                    if data_start >= 0 and data_end > data_start:
                        data = json.loads(payload[data_start:data_end])
                        if task_id in _TASKS:
                            _TASKS[task_id].progress_pct = data.get("pct", 50.0)
                            _TASKS[task_id].stage = data.get("stage", "")
                            _TASKS[task_id].status = "running"
            except Exception:
                pass

        resolved: ResolvedTarget
        if need_account:
            customer_token_raw = str(params.get("token") or "").strip() or ""
            bnet_tag_raw = str(params.get("battletag") or "").strip()
            bm = getattr(state, "bindings_manager", None)
            binding_rec = None
            if bm is not None and customer_token_raw:
                binding_rec = bm.get(customer_token_raw)

            if bnet_tag_raw:
                if "#" not in bnet_tag_raw:
                    raise HTTPException(status_code=400, detail="BattleTag 格式不正确（需要包含 #）")
                customer_token = ""
                bnet_id = bnet_tag_raw
                display_name = bnet_tag_raw
                source = "inline"
                if binding_rec is not None and getattr(binding_rec, "customer_token", None):
                    customer_token = binding_rec.customer_token
                    bnet_id = binding_rec.bnet_id or bnet_tag_raw
                    if binding_rec.display_name:
                        display_name = binding_rec.display_name
                resolved = ResolvedTarget(
                    token=customer_token_raw,
                    battletag=bnet_tag_raw,
                    bnet_id=bnet_id,
                    customer_token=customer_token,
                    display_name=display_name,
                    source=source,
                )
            else:
                if bm is None:
                    raise HTTPException(status_code=503, detail="绑定系统未初始化。")
                if binding_rec is None:
                    raise HTTPException(
                        status_code=400,
                        detail="当前 token 尚未绑定账号。请先绑定，或在查询时传入 battletag。",
                    )
                if not binding_rec.customer_token and not binding_rec.battletag:
                    raise HTTPException(status_code=400, detail="绑定记录中缺少有效信息，请重新绑定。")
                resolved = ResolvedTarget(
                    token=customer_token_raw,
                    battletag=binding_rec.battletag,
                    bnet_id=binding_rec.bnet_id or binding_rec.battletag,
                    customer_token=binding_rec.customer_token,
                    display_name=binding_rec.display_name or binding_rec.battletag,
                    source="binding",
                )
        else:
            resolved = ResolvedTarget(
                token="",
                battletag="",
                bnet_id="",
                customer_token="",
                display_name="",
                source="inline",
            )

        result = await handler(params, state, resolved, _send)

        if task_id in _TASKS:
            _TASKS[task_id].progress_pct = 100.0
            _TASKS[task_id].stage = "完成"
            _TASKS[task_id].status = "done"
            _TASKS[task_id].result = result
            _TASKS[task_id].completed_at = time.time()
        logger.info("Task %s completed successfully", task_id)

    except HTTPException as exc:
        if task_id in _TASKS:
            _TASKS[task_id].status = "error"
            _TASKS[task_id].error = str(exc.detail)
            _TASKS[task_id].error_code = exc.status_code
            _TASKS[task_id].completed_at = time.time()
        logger.error("Task %s failed with HTTP error: %s", task_id, exc.detail)

    except Exception as exc:
        if task_id in _TASKS:
            _TASKS[task_id].status = "error"
            _TASKS[task_id].error = f"查询失败：{exc}"
            _TASKS[task_id].error_code = 500
            _TASKS[task_id].completed_at = time.time()
        logger.exception("Task %s failed with exception", task_id)

    finally:
        _cleanup_expired_tasks()


@router.post("/create")
async def create_task(request: Request, body: Dict[str, Any] = Body(...)):
    _cleanup_expired_tasks()

    endpoint = str(body.get("endpoint") or "").strip()
    params_raw = body.get("params") or {}
    if not isinstance(params_raw, dict):
        params_raw = {}

    if not endpoint:
        raise HTTPException(status_code=400, detail="请提供 endpoint")

    if endpoint not in _ENDPOINT_DISPATCH:
        raise HTTPException(status_code=400, detail=f"不支持的 endpoint: {endpoint}")

    params: Dict[str, Any] = {}
    for k, v in params_raw.items():
        if v is None:
            continue
        params[str(k)] = v

    state: Optional[AppState] = getattr(request.app.state, "ow_app", None)
    if state is None:
        raise HTTPException(status_code=503, detail="应用尚未初始化完成")

    task_id = str(uuid.uuid4())[:8]
    _TASKS[task_id] = TaskState(task_id=task_id)

    asyncio.create_task(_run_task(task_id, endpoint, params, state))

    return {
        "success": True,
        "data": {
            "task_id": task_id,
            "status": "pending",
            "message": "任务已创建，请轮询 /api/task/{task_id} 获取结果",
        },
    }


@router.get("/{task_id}")
async def get_task(task_id: str):
    _cleanup_expired_tasks()

    task = _TASKS.get(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")

    response = {
        "success": True,
        "data": {
            "task_id": task.task_id,
            "status": task.status,
            "progress_pct": round(task.progress_pct, 1),
            "stage": task.stage,
        },
    }

    if task.status == "done":
        response["data"]["result"] = task.result
        response["data"]["completed_at"] = task.completed_at
    elif task.status == "error":
        response["success"] = False
        response["data"]["error"] = task.error
        response["data"]["error_code"] = task.error_code

    return response


@router.get("/list")
async def list_tasks():
    _cleanup_expired_tasks()
    return {
        "success": True,
        "data": {
            "count": len(_TASKS),
            "tasks": [
                {
                    "task_id": t.task_id,
                    "status": t.status,
                    "progress_pct": round(t.progress_pct, 1),
                    "stage": t.stage,
                    "created_at": t.created_at,
                }
                for t in _TASKS.values()
            ],
        },
    }


@router.delete("/{task_id}")
async def delete_task(task_id: str):
    if task_id in _TASKS:
        del _TASKS[task_id]
        return {"success": True, "message": "任务已删除"}
    raise HTTPException(status_code=404, detail="任务不存在")
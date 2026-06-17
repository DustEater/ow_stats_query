from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..app_context import AppState
from ..response_utils import error_response, image_response, text_response
from .utils import feature_enabled, get_app_state

router = APIRouter(prefix="/api", tags=["hero"])


@router.get("/hero-pick-rate")
async def get_hero_pick_rate(
    mode: str = Query("competitive", description="quick | competitive"),
    rank: str = Query("all", description="all | bronze | silver | gold | platinum | diamond | master | grandmaster | champion"),
    state: AppState = Depends(get_app_state),
):
    if state.pick_rate is None or not feature_enabled(state.config, "enable_pick_rate"):
        return error_response("英雄选取率查询功能未启用", 503)
    prefer_img = (state.config.get("output") or {}).get("prefer_image_for_pick_rate", True)
    cn_map = {
        "快速": "quick", "竞技": "competitive", "全部": "all",
        "青铜": "bronze", "白银": "silver", "黄金": "gold",
        "铂金": "platinum", "钻石": "diamond", "大师": "master",
        "宗师": "grandmaster", "冠军": "champion",
    }
    mode_en = cn_map.get(mode, mode)
    rank_en = cn_map.get(rank, rank)

    try:
        method = None
        for name in ("query_pick_rate", "get_pick_rate", "query"):
            candidate = getattr(state.pick_rate, name, None)
            if callable(candidate):
                method = candidate
                break
        if method is None:
            raise HTTPException(status_code=500, detail="英雄选取率模块接口不匹配")
        result = await method(mode=mode_en, rank=rank_en, render=prefer_img)

        if prefer_img and getattr(result, "image", None):
            return image_response(result.image, fallback_text="英雄热度榜单：{0} / {1}".format(mode_en, rank_en))
        return text_response("英雄热度榜单：{0} / {1}".format(mode_en, rank_en))
    except HTTPException:
        raise
    except Exception as exc:
        return error_response("查询失败：{0}".format(exc), 500)


@router.get("/hero-perk")
async def get_hero_perk(
    hero: str = Query(..., description="英雄名（中文或英文均可）"),
    state: AppState = Depends(get_app_state),
):
    if state.hero_perk is None:
        return error_response("英雄威能查询功能未启用", 503)
    prefer_img = (state.config.get("output") or {}).get("prefer_image_for_pick_rate", True)

    try:
        method = None
        for name in ("query_perk", "get_perk", "query"):
            candidate = getattr(state.hero_perk, name, None)
            if callable(candidate):
                method = candidate
                break
        if method is None:
            raise HTTPException(status_code=500, detail="英雄威能模块接口不匹配")
        result = await method(hero_name=hero, render=prefer_img)

        if prefer_img and getattr(result, "image", None):
            return image_response(result.image, fallback_text="英雄威能：{0}".format(hero))
        return text_response("英雄威能：{0}".format(hero))
    except HTTPException:
        raise
    except Exception as exc:
        return error_response("查询失败：{0}".format(exc), 500)


@router.get("/hero-wiki")
async def get_hero_wiki(
    hero: str = Query(..., description="英雄名"),
    question: Optional[str] = Query(None, description="可选问题；为空则返回英雄资料卡"),
    state: AppState = Depends(get_app_state),
):
    if state.hero_wiki is None:
        return error_response("英雄维基查询功能未启用", 503)

    try:
        method = None
        for name in ("query_wiki", "get_wiki", "query"):
            candidate = getattr(state.hero_wiki, name, None)
            if callable(candidate):
                method = candidate
                break
        if method is None:
            raise HTTPException(status_code=500, detail="英雄维基模块接口不匹配")
        result = await method(hero_name=hero, question=question, render=True)

        if getattr(result, "image", None):
            return image_response(result.image, fallback_text="英雄维基：{0}".format(hero))
        return text_response("英雄维基：{0}".format(hero) + (" - {0}".format(question) if question else ""))
    except HTTPException:
        raise
    except Exception as exc:
        return error_response("查询失败：{0}".format(exc), 500)

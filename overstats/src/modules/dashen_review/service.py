from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import httpx


try:
    from overstats.config import config as app_config
except ModuleNotFoundError:
    try:
        from config import config as app_config
    except ModuleNotFoundError:
        app_config = object()

try:
    from overstats.src.modules.bnet_search import BnetSearchModule, BnetSearchResult, bnet_search_module
    from overstats.src.modules.dashen_match.requests import DashenMatchRequests
    from overstats.src.modules.errors import ModuleError
except ModuleNotFoundError:
    try:
        from src.modules.bnet_search import BnetSearchModule, BnetSearchResult, bnet_search_module
        from src.modules.dashen_match.requests import DashenMatchRequests
        from src.modules.errors import ModuleError
    except ModuleNotFoundError:
        ModuleError = Exception
        bnet_search_module = None

from .engine import DashenReviewEngine, ROLE_NAMES_CN
from .requests import DashenReviewQuery, DashenReviewResult

try:
    from overstats.src.modules.ai_prompt import (
        build_multi_match_review_prompt,
        calculate_review_scores,
    )
except ModuleNotFoundError:
    try:
        from src.modules.ai_prompt import (
            build_multi_match_review_prompt,
            calculate_review_scores,
        )
    except ModuleNotFoundError:
        build_multi_match_review_prompt = None
        calculate_review_scores = None



def _sanitize_api_key(value: Any) -> str:
    text = str(value or "").strip()
    if not text or "replace-with-your" in text.lower():
        return ""
    return text


def _analysis_model_for_base_url(base_url: str) -> str:
    injected_model = str(getattr(app_config, "ANALYSIS_MODEL", "") or "").strip()
    if injected_model:
        return injected_model
    normalized = str(base_url or "").strip().lower()
    if "generativelanguage.googleapis.com" in normalized or "googleapis.com" in normalized:
        return str(getattr(app_config, "ANALYSIS_GOOGLE_MODEL", "gemini-3.1-flash-lite-preview") or "gemini-3.1-flash-lite-preview")
    if "deepseek" in normalized:
        return str(getattr(app_config, "ANALYSIS_DEEPSEEK_MODEL", "deepseek-chat") or "deepseek-chat")
    return str(getattr(app_config, "ANALYSIS_OPENAI_MODEL", "gpt-4o-mini") or "gpt-4o-mini")


def _chat_completion_url(base_url: str) -> str:
    base = str(base_url or "").rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    if base.endswith("/v1"):
        return f"{base}/chat/completions"
    return f"{base}/chat/completions"


def _extract_llm_message_content(payload: Any) -> str:
    if not isinstance(payload, dict):
        return ""
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            message = first.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if content:
                    return str(content)
            content = first.get("content")
            if isinstance(content, list) and content:
                parts = []
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        parts.append(str(item.get("text") or ""))
                return "\n".join(parts)
    if isinstance(payload.get("text"), str):
        return payload["text"]
    if isinstance(payload.get("response"), str):
        return payload["response"]
    return str(payload)


def _strip_thinking(text: str) -> str:
    if not text:
        return ""
    result = re.sub(r"<think>[\s\S]*?</think>", "", text, flags=re.IGNORECASE)
    result = re.sub(r"```json\s*|\s*```", "", result, flags=re.IGNORECASE)
    return result.strip()


def _parse_analysis_json(text: str) -> Dict[str, Any]:
    if not text:
        return {"fallback_text": "AI分析返回空内容"}
    cleaned = _strip_thinking(text)
    try:
        return json.loads(cleaned)
    except Exception:
        matches = re.findall(r"\{[^{}]*\}", cleaned)
        for candidate in reversed(matches):
            try:
                return json.loads(candidate)
            except Exception:
                continue
        first_brace = cleaned.find("{")
        last_brace = cleaned.rfind("}")
        if first_brace >= 0 and last_brace > first_brace:
            substring = cleaned[first_brace:last_brace + 1]
            try:
                return json.loads(substring)
            except Exception:
                pass
        return {"fallback_text": "AI分析输出格式异常，无法解析为 JSON。"}


async def _call_openai_compatible(
    url: str,
    api_key: str,
    payload: Dict[str, Any],
) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    if "generativelanguage" in url.lower():
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
    if "deepseek" in url.lower():
        payload = dict(payload)
        payload.setdefault("response_format", {"type": "json_object"})
    async with httpx.AsyncClient(timeout=120) as client:
        response = await client.post(url, json=payload, headers=headers)
        try:
            return response.json()
        except Exception:
            return {"error": f"HTTP {response.status_code}: {response.text[:200]}"}


@dataclass
class DashenReviewService:
    """复盘功能的业务层。"""

    engine: Optional[DashenReviewEngine] = None
    match_requests: Optional[DashenMatchRequests] = None

    def _get_engine(self) -> DashenReviewEngine:
        if self.engine is None:
            self.engine = DashenReviewEngine(match_requests=self.match_requests)
        return self.engine

    async def query_review(
        self,
        *,
        battletag: str = "",
        customer_token: str = "",
        bnet_id: str = "",
        limit: int = 30,
        include_previous_season: bool = True,
        include_fight: bool = True,
        use_ai: bool = True,
    ) -> DashenReviewResult:
        resolved_customer_token = customer_token
        if not resolved_customer_token and bnet_search_module is not None:
            lookup_text = bnet_id or battletag
            if lookup_text:
                try:
                    search_out = await bnet_search_module.search(lookup_text, render=False)
                    if search_out and getattr(search_out, "result", None):
                        resolved_customer_token = str(getattr(search_out.result, "customer_token", "") or "")
                except Exception:
                    pass

        if not resolved_customer_token:
            raise ModuleError(
                error="missing_customer_token",
                message="需要 customer_token 或可解析的 battletag/bnet_id 才能查询历史对局。",
                status_code=400,
            )

        query = DashenReviewQuery(
            customer_token=resolved_customer_token,
            bnet_id=bnet_id or battletag,
            full_id=bnet_id or battletag,
            icon_url="",
            limit=limit,
            include_previous_season=include_previous_season,
            include_fight=include_fight,
            use_ai=use_ai,
        )

        from dataclasses import replace

        engine = self._get_engine()
        review_result = await engine.build_review(resolved_customer_token, query)

        if use_ai:
            try:
                ai_analysis = await self._generate_ai_analysis(review_result, engine)
                review_result = replace(review_result, ai_analysis=ai_analysis)
            except Exception as exc:
                print(f"[review] AI analysis failed: {exc}")
                review_result = replace(
                    review_result,
                    ai_analysis={"fallback_text": f"AI分析生成失败：{type(exc).__name__}"},
                )

        return review_result

    def _build_overview_text(self, review_result: DashenReviewResult) -> str:
        """从 review_result.overview 构建总览文本。"""
        ov = review_result.overview
        lines = [
            f"【总览数据】",
            f"总对局数：{ov.total_matches}",
            f"胜场：{ov.total_wins} / 败场：{ov.total_losses}",
            f"综合胜率：{round(ov.overall_win_rate, 1)}%",
            f"平均KDA：{round(ov.overall_avg_kill, 1)} / {round(ov.overall_avg_death, 2)} / {round(ov.overall_avg_assist, 1)}",
            f"KDA指数：{round(ov.overall_kda, 2)}",
            f"时间范围：{ov.date_range_desc}",
        ]
        if ov.hero_counts:
            hero_lines = []
            for idx, (hero_name, count) in enumerate(ov.hero_counts.items(), 1):
                hero_lines.append(f"  {idx}. {hero_name}: {count} 场")
            lines.append("常用英雄：")
            lines.extend(hero_lines)
        if ov.role_distribution:
            role_lines = []
            for role_type, count in ov.role_distribution.items():
                role_name = ROLE_NAMES_CN.get(role_type, role_type)
                role_lines.append(f"  {role_name}：{count} 场")
            lines.append("位置分布：")
            lines.extend(role_lines)
        return "\n".join(lines)

    def _build_role_text_sections(self, review_result: DashenReviewResult) -> Dict[str, str]:
        """从 review_result.role_stats 构建各位置文本。"""
        sections: Dict[str, str] = {}
        for role_type, role_stat in review_result.role_stats.items():
            role_name = ROLE_NAMES_CN.get(role_type, role_type)
            lines = [
                f"【{role_name}位置数据】",
                f"对局数：{role_stat.match_count}",
                f"胜场：{role_stat.win_count} / 败场：{role_stat.loss_count}",
                f"胜率：{round(role_stat.win_rate, 1)}%",
                f"平均KDA：{round(role_stat.avg_kill, 1)} / {round(role_stat.avg_death, 2)} / {round(role_stat.avg_assist, 1)}",
                f"KDA指数：{round(role_stat.kda, 2)}",
            ]
            if role_stat.heroes:
                hero_lines = []
                for idx, hero in enumerate(role_stat.heroes[:5], 1):
                    hero_name = hero.get("hero_name", str(hero.get("hero_guid", "")))
                    count = hero.get("match_count", 0)
                    win_rate = hero.get("win_rate", 0)
                    hero_lines.append(f"  {idx}. {hero_name} — {count} 场，胜率 {round(win_rate, 1)}%")
                lines.append("主要英雄：")
                lines.extend(hero_lines)
            sections[role_name] = "\n".join(lines)
        return sections

    async def _generate_ai_analysis(
        self,
        review_result: DashenReviewResult,
        engine: DashenReviewEngine,
    ) -> Dict[str, Any]:
        base_url = str(getattr(app_config, "ANALYSIS_BASE_URL", "") or "").strip()
        api_key = _sanitize_api_key(getattr(app_config, "ANALYSIS_API_KEY", ""))
        if not base_url or not api_key:
            return {"fallback_text": "AI复盘未配置 ANALYSIS_BASE_URL / ANALYSIS_API_KEY。"}

        # 复用 ai_prompt 模块：一次调用，和锐评用同样的人格化设定 + 助攻判读补充规则
        if build_multi_match_review_prompt is not None:
            overview_text = self._build_overview_text(review_result)
            role_text_sections = self._build_role_text_sections(review_result)
            score_bundle = calculate_review_scores(overview_text, role_text_sections)
            target_id = getattr(review_result, "overview", None)
            if target_id is not None:
                target_id = str(getattr(review_result, "player_id", "") or "近期历史对局")
            else:
                target_id = "近期历史对局"
            prompt = build_multi_match_review_prompt(
                config_obj=app_config,
                target_id=target_id,
                overview_text=overview_text,
                role_text_sections=role_text_sections,
                score_bundle=score_bundle,
            )
            model = _analysis_model_for_base_url(base_url)
            url = _chat_completion_url(base_url)
            try:
                raw = await _call_openai_compatible(
                    url,
                    api_key,
                    {
                        "model": model,
                        "temperature": 0.2,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                )
                parsed = _parse_analysis_json(_extract_llm_message_content(raw))
                if parsed:
                    return {"json": parsed, "footer_source": "AI复盘"}
                return {"fallback_text": f"AI复盘生成失败：invalid json ({model})"}
            except Exception as exc:
                return {"fallback_text": f"AI复盘生成失败：{type(exc).__name__}: {exc}"}
        else:
            # 兜底：ai_prompt 不可用时，回退到旧的4次调用模式
            prompts = engine.build_ai_prompts(review_result.overview, review_result.role_stats)
            model = _analysis_model_for_base_url(base_url)
            url = _chat_completion_url(base_url)
            results: Dict[str, Any] = {}

            overview_prompt = """你是资深电竞数据分析师。根据玩家近期历史对局数据，给出整体评价。
要求输出严格的 JSON 结构，只输出纯 JSON，不要任何解释和代码块标记。
输出格式：{{
  "player_rating": "S/A/B/C/D",
  "general_summary": "一句话核心评价",
  "strength_points": ["优点1", "优点2"],
  "weakness_points": ["问题1", "问题2"],
  "position_suggestion": "位置选择建议",
  "improvement_tips": "提升建议",
  "extra_encouragement": "简短鼓励语"
}}
【原始对局数据】
""" + prompts.get("overview", "")
            try:
                raw = await _call_openai_compatible(
                    url,
                    api_key,
                    {
                        "model": model,
                        "temperature": 0.2,
                        "messages": [{"role": "user", "content": overview_prompt}],
                    },
                )
                parsed = _parse_analysis_json(_extract_llm_message_content(raw))
                results["overview"] = parsed
            except Exception as exc:
                results["overview"] = {"fallback_text": f"总览分析失败：{type(exc).__name__}"}

            for role_type in ["tank", "dps", "healer"]:
                if role_type not in prompts:
                    continue
                role_data = prompts[role_type]
                role_name_cn = ROLE_NAMES_CN.get(role_type, role_type)
                role_prompt = f"""你是资深电竞数据分析师。根据玩家在{role_name_cn}位置的近期历史对局数据，给出详细评价。
要求输出严格的 JSON 结构，只输出纯 JSON，不要任何解释和代码块标记。
输出格式：{{{{
  "role_rating": "S/A/B/C/D",
  "role_summary": "一句话评价",
  "hero_performance": "主要英雄表现",
  "position_insight": "位置打法洞察",
  "win_loss_pattern": "胜负规律分析",
  "kda_trend": "KDA趋势分析",
  "improvement_suggestion": "针对性提升建议",
  "extra": "鼓励语/有趣点评"
}}}}
【位置数据】
{role_data}
"""
                try:
                    raw = await _call_openai_compatible(
                        url,
                        api_key,
                        {
                            "model": model,
                            "temperature": 0.2,
                            "messages": [{"role": "user", "content": role_prompt}],
                        },
                    )
                    parsed = _parse_analysis_json(_extract_llm_message_content(raw))
                    results[role_type] = parsed
                except Exception as exc:
                    results[role_type] = {"fallback_text": f"{role_name_cn}位置分析失败：{type(exc).__name__}"}

            return results


@dataclass
class DashenReviewReplies:
    replies: List[Dict[str, Any]]
    overview: Dict[str, Any]
    role_stats: Dict[str, Any]
    ai_analysis: Optional[Dict[str, Any]] = None
    resolved_bnet: Optional[Any] = None

    @property
    def display_name(self) -> str:
        if self.resolved_bnet is not None:
            full_id = getattr(self.resolved_bnet, "full_id", None)
            if full_id:
                return str(full_id)
        return "玩家"


class DashenReviewModule:
    """用于 API 路由层的复盘模块包装器，风格与 DashenMatchModule 一致。"""

    def __init__(
        self,
        api_client: Any = None,
        search_module: Any = None,
    ) -> None:
        try:
            match_requests = DashenMatchRequests(api_client=api_client) if DashenMatchRequests else None
        except Exception:
            match_requests = None
        self.service = DashenReviewService(match_requests=match_requests)
        self.search_module = search_module or bnet_search_module

    async def query_review_replies(
        self,
        *,
        customer_token: str = "",
        bnet_id: str = "",
        full_id: str = "",
        limit: int = 30,
        use_ai: bool = True,
    ) -> DashenReviewReplies:
        """返回可渲染的复盘结果（总览 + 坦克/输出/辅助位置分析）。"""
        display_bnet_id = bnet_id or full_id or ""
        review_result = await self.service.query_review(
            battletag=full_id,
            customer_token=customer_token,
            bnet_id=display_bnet_id,
            limit=limit,
            include_previous_season=True,
            include_fight=True,
            use_ai=use_ai,
        )

        # 延迟导入渲染层
        replies: List[Dict[str, Any]] = []
        try:
            from .render import render_review_replies

            text_replies = render_review_replies(review_result, player_id=display_bnet_id or "玩家")
            for item in text_replies or []:
                if isinstance(item, dict):
                    replies.append(item)
        except Exception as exc:
            print(f"[review] render text failed: {exc}")
            replies.append({"type": "text", "data": "复盘文本渲染失败。"})

        if not replies:
            replies.append({"type": "text", "data": "未生成任何复盘结果。"})

        overview_dict = (
            review_result.overview.to_dict()
            if hasattr(review_result.overview, "to_dict")
            else {}
        )

        role_stats_dict = {}
        for role_name, stats in (review_result.role_stats or {}).items():
            if hasattr(stats, "to_dict"):
                role_stats_dict[role_name] = stats.to_dict()
            else:
                role_stats_dict[role_name] = stats

        resolved_bnet = None
        if self.search_module is not None and display_bnet_id:
            try:
                search_out = await self.search_module.search(display_bnet_id, render=False)
                if search_out is not None and hasattr(search_out, "result"):
                    resolved_bnet = search_out.result
            except Exception:
                resolved_bnet = None

        return DashenReviewReplies(
            replies=replies,
            overview=overview_dict,
            role_stats=role_stats_dict,
            ai_analysis=review_result.ai_analysis or {},
            resolved_bnet=resolved_bnet,
        )


dashen_review_service = DashenReviewService()
dashen_review_module = DashenReviewModule()

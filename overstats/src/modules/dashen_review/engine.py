from __future__ import annotations

import datetime
import json
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


try:
    from overstats.src.modules.dashen_match.requests import DashenMatchRequests
    from overstats.src.modules.query_tool import load_query_tool
except ModuleNotFoundError:
    try:
        from src.modules.dashen_match.requests import DashenMatchRequests
        from src.modules.query_tool import load_query_tool
    except ModuleNotFoundError:
        DashenMatchRequests = None
        load_query_tool = None

from .requests import DashenReviewQuery, ReviewOverview, RoleStats, DashenReviewResult


GAME_TIME_GUID = "603482350067646497"
KILL_GUID = "603482350067646495"
ASSIST_GUID = "603482350067648392"
DEATH_GUID = "603482350067646506"

ROLE_ORDER = {"tank": 0, "dps": 1, "healer": 2}
ROLE_NAMES_CN = {"tank": "坦克", "dps": "输出", "healer": "辅助"}
ROLE_COLORS = {
    "tank": (76, 157, 255),
    "dps": (255, 122, 94),
    "healer": (88, 199, 126),
}


def _load_ow_config() -> Dict[str, Any]:
    try:
        if load_query_tool is not None:
            return load_query_tool()
    except Exception:
        pass
    return {}


def _normalize_role(role: Any) -> str:
    if not role:
        return ""
    normalized = str(role).strip().lower()
    if normalized == "support":
        return "healer"
    if normalized in {"tank", "dps", "healer"}:
        return normalized
    return ""


def _find_hero(config: Dict[str, Any], hero_guid: Any) -> Dict[str, Any]:
    if not hero_guid:
        return {}
    guid_str = str(hero_guid)
    for item in config.get("heroList", []) or []:
        for key in ("heroGuid", "heroId", "guid", "id"):
            if str(item.get(key) or "") == guid_str:
                return item
    return {}


def _hero_role_type(config: Dict[str, Any], hero_guid: Any) -> str:
    hero_info = _find_hero(config, hero_guid)
    return _normalize_role(hero_info.get("roleType"))


def _hero_name(config: Dict[str, Any], hero_guid: Any) -> str:
    hero_info = _find_hero(config, hero_guid)
    return str(hero_info.get("name") or str(hero_guid or "未知英雄"))


def _match_primary_role(config: Dict[str, Any], hero_list: List[Dict[str, Any]]) -> str:
    if not hero_list:
        return ""
    role_time: Dict[str, float] = defaultdict(float)
    for hero in hero_list:
        if not isinstance(hero, dict):
            continue
        stat_map = hero.get("statMap") or {}
        game_time = float(stat_map.get(GAME_TIME_GUID, 0) or 0)
        if game_time <= 0:
            continue
        hero_guid = hero.get("heroGuid") or hero.get("heroId")
        role_type = _hero_role_type(config, hero_guid)
        if role_type:
            role_time[role_type] += game_time
    if not role_time:
        return ""
    return max(role_time.items(), key=lambda x: x[1])[0]


def _format_date_range(ts_list: List[int]) -> str:
    if not ts_list:
        return "未知"
    min_ts = min(ts_list)
    max_ts = max(ts_list)
    try:
        start = datetime.datetime.fromtimestamp(min_ts / 1000) if min_ts > 0 else None
        end = datetime.datetime.fromtimestamp(max_ts / 1000) if max_ts > 0 else None
        if start and end:
            return f"{start.strftime('%Y-%m-%d')} 至 {end.strftime('%Y-%m-%d')}"
        if end:
            return f"截至 {end.strftime('%Y-%m-%d')}"
    except Exception:
        pass
    return "未知"


@dataclass
class DashenReviewEngine:
    """复盘功能的核心分析引擎。"""

    match_requests: Optional[DashenMatchRequests] = None

    def _get_requests(self) -> DashenMatchRequests:
        if self.match_requests is not None:
            return self.match_requests
        if DashenMatchRequests is not None:
            return DashenMatchRequests()
        raise RuntimeError("DashenMatchRequests is not available")

    async def collect_recent_matches(
        self,
        customer_token: str,
        limit: int,
        include_previous_season: bool,
        include_fight: bool,
    ) -> List[Dict[str, Any]]:
        requests = self._get_requests()
        query_type = getattr(requests, "__class__", None)
        from overstats.src.modules.dashen_match.requests import DashenMatchQuery as _MatchQuery
        query = _MatchQuery(
            customer_token=customer_token,
            seasons=None,
            include_previous_season=include_previous_season,
            include_fight=include_fight,
            target_count=limit,
            filters={},
        )
        try:
            matches = await requests.list_recent_matches(query)
            return [dict(m) for m in matches if isinstance(m, dict)]
        except Exception as exc:
            print(f"[review] failed to list recent matches: {exc}")
            return []

    def _extract_hero_list(self, match: Dict[str, Any]) -> List[Dict[str, Any]]:
        hero_list = match.get("heroList") or []
        if hero_list:
            return [dict(h) for h in hero_list if isinstance(h, dict)]
        data = match.get("data") if isinstance(match, dict) else None
        if isinstance(data, dict):
            return [dict(h) for h in (data.get("heroList") or []) if isinstance(h, dict)]
        return []

    def _match_summary(self, match: Dict[str, Any]) -> Dict[str, Any]:
        result = int(match.get("matchRet") or match.get("result") or 0)
        kill = float(match.get("kill") or match.get("heroKill") or 0)
        assist = float(match.get("assist") or 0)
        death = float(match.get("death") or 0)
        hero_guid = str(match.get("heroGuid") or match.get("heroId") or "")
        begin_ts = int(match.get("beginTs") or 0)
        hero_list = self._extract_hero_list(match)
        return {
            "result": result,
            "kill": kill,
            "assist": assist,
            "death": death,
            "hero_guid": hero_guid,
            "begin_ts": begin_ts,
            "hero_list": hero_list,
        }

    def aggregate_by_role(
        self,
        matches: List[Dict[str, Any]],
        config: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, RoleStats]:
        if config is None:
            config = _load_ow_config()
        per_role_summaries: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        per_role_hero_time: Dict[str, Dict[str, float]] = defaultdict(lambda: defaultdict(float))
        for match in matches:
            if not isinstance(match, dict):
                continue
            summary = self._match_summary(match)
            hero_guid = summary["hero_guid"]
            hero_list = summary["hero_list"]
            role = ""
            if hero_list:
                role = _match_primary_role(config, hero_list)
            if not role and hero_guid:
                role = _hero_role_type(config, hero_guid)
            if not role:
                continue
            per_role_summaries[role].append(summary)
            if hero_list:
                for hero in hero_list:
                    if not isinstance(hero, dict):
                        continue
                    h_guid = str(hero.get("heroGuid") or hero.get("heroId") or "")
                    if not h_guid:
                        continue
                    stat_map = hero.get("statMap") or {}
                    game_time = float(stat_map.get(GAME_TIME_GUID, 0) or 0)
                    if game_time > 0:
                        per_role_hero_time[role][h_guid] += game_time
            elif hero_guid:
                per_role_hero_time[role][hero_guid] += 1.0

        role_stats: Dict[str, RoleStats] = {}
        for role_type in ["tank", "dps", "healer"]:
            summaries = per_role_summaries.get(role_type, [])
            if not summaries:
                continue
            match_count = len(summaries)
            wins = sum(1 for s in summaries if s["result"] == 1)
            losses = match_count - wins
            total_kill = sum(s["kill"] for s in summaries)
            total_assist = sum(s["assist"] for s in summaries)
            total_death = sum(s["death"] for s in summaries)
            hero_entries = sorted(
                per_role_hero_time[role_type].items(),
                key=lambda x: x[1],
                reverse=True,
            )
            top_heroes = []
            total_game_time = 0
            for h_guid, h_time in hero_entries[:5]:
                hero_info = _find_hero(config, h_guid)
                name = hero_info.get("name") if hero_info else str(h_guid)
                game_time_int = int(h_time)
                total_game_time += game_time_int
                top_heroes.append({
                    "hero_guid": h_guid,
                    "name": str(name),
                    "game_time": game_time_int,
                })
            role_stats[role_type] = RoleStats(
                role_type=role_type,
                match_count=match_count,
                win_count=wins,
                loss_count=losses,
                avg_kill=(total_kill / match_count if match_count > 0 else 0),
                avg_assist=(total_assist / match_count if match_count > 0 else 0),
                avg_death=(total_death / match_count if match_count > 0 else 0),
                total_game_time_sec=total_game_time,
                heroes=top_heroes,
            )
        return role_stats

    def build_overview(
        self,
        matches: List[Dict[str, Any]],
        role_stats: Dict[str, RoleStats],
        config: Optional[Dict[str, Any]] = None,
    ) -> ReviewOverview:
        if config is None:
            config = _load_ow_config()
        total_matches = len(matches)
        total_wins = 0
        total_kill = 0.0
        total_assist = 0.0
        total_death = 0.0
        hero_counts: Dict[str, int] = defaultdict(int)
        ts_list: List[int] = []
        for match in matches:
            if not isinstance(match, dict):
                continue
            summary = self._match_summary(match)
            total_wins += 1 if summary["result"] == 1 else 0
            total_kill += summary["kill"]
            total_assist += summary["assist"]
            total_death += summary["death"]
            if summary["hero_guid"]:
                hero_name = _hero_name(config, summary["hero_guid"])
                hero_counts[hero_name] += 1
            if summary["begin_ts"] > 0:
                ts_list.append(summary["begin_ts"])
        total_losses = total_matches - total_wins
        role_distribution: Dict[str, int] = {
            role: stats.match_count for role, stats in role_stats.items()
        }
        avg_kill = total_kill / max(1, total_matches)
        avg_assist = total_assist / max(1, total_matches)
        avg_death = total_death / max(1, total_matches)
        kda = (avg_kill + avg_assist) / max(0.1, avg_death)
        win_rate = total_wins / max(1, total_matches) * 100.0
        sorted_hero_counts = sorted(hero_counts.items(), key=lambda x: x[1], reverse=True)[:10]
        return ReviewOverview(
            total_matches=total_matches,
            total_wins=total_wins,
            total_losses=total_losses,
            overall_win_rate=win_rate,
            overall_avg_kill=avg_kill,
            overall_avg_assist=avg_assist,
            overall_avg_death=avg_death,
            overall_kda=kda,
            date_range_desc=_format_date_range(ts_list),
            hero_counts=dict(sorted_hero_counts),
            role_distribution=role_distribution,
        )

    def build_ai_prompts(
        self,
        overview: ReviewOverview,
        role_stats: Dict[str, RoleStats],
    ) -> Dict[str, str]:
        config = _load_ow_config()
        overview_text = self._format_overview_for_prompt(overview, role_stats, config)
        role_prompts: Dict[str, str] = {}
        for role_type in ["tank", "dps", "healer"]:
            if role_type in role_stats:
                role_prompts[role_type] = self._format_role_for_prompt(role_type, role_stats[role_type], config)
        result = {"overview": overview_text}
        result.update(role_prompts)
        return result

    def _format_overview_for_prompt(
        self,
        overview: ReviewOverview,
        role_stats: Dict[str, RoleStats],
        config: Dict[str, Any],
    ) -> str:
        lines: List[str] = []
        lines.append("【玩家对局数据总览】")
        lines.append(f"总对局数：{overview.total_matches}")
        lines.append(f"胜/负：{overview.total_wins}/{overview.total_losses}")
        lines.append(f"总胜率：{overview.overall_win_rate:.1f}%")
        lines.append(f"平均KDA：{overview.overall_avg_kill:.1f}/{overview.overall_avg_assist:.1f}/{overview.overall_avg_death:.2f} (KDA={overview.overall_kda:.2f})")
        lines.append(f"时间范围：{overview.date_range_desc}")
        lines.append("")
        lines.append("【位置分布】")
        for role_type in ["tank", "dps", "healer"]:
            if role_type in role_stats:
                stats = role_stats[role_type]
                name_cn = ROLE_NAMES_CN.get(role_type, role_type)
                lines.append(f"- {name_cn}：{stats.match_count} 场，胜率 {stats.win_rate:.1f}%")
        lines.append("")
        lines.append("【常用英雄 Top 5】")
        top_heroes = sorted(overview.hero_counts.items(), key=lambda x: x[1], reverse=True)[:5]
        for hero_name, count in top_heroes:
            lines.append(f"- {hero_name}：{count} 场")
        return "\n".join(lines)

    def _format_role_for_prompt(
        self,
        role_type: str,
        stats: RoleStats,
        config: Dict[str, Any],
    ) -> str:
        lines: List[str] = []
        name_cn = ROLE_NAMES_CN.get(role_type, role_type)
        lines.append(f"【{name_cn}位置详细分析】")
        lines.append(f"对局数：{stats.match_count}")
        lines.append(f"胜/负：{stats.win_count}/{stats.loss_count}")
        lines.append(f"胜率：{stats.win_rate:.1f}%")
        lines.append(f"平均KDA：{stats.avg_kill:.1f}/{stats.avg_assist:.1f}/{stats.avg_death:.2f} (KDA={stats.kda:.2f})")
        if stats.heroes:
            lines.append("常用英雄：")
            for hero in stats.heroes[:3]:
                minutes = int(hero.get("game_time", 0)) // 60
                lines.append(f"  - {hero.get('name', '未知英雄')}：约 {minutes} 分钟")
        return "\n".join(lines)

    async def build_review(self, customer_token: str, query: DashenReviewQuery) -> DashenReviewResult:
        config = _load_ow_config()
        matches = await self.collect_recent_matches(
            customer_token=customer_token,
            limit=query.limit,
            include_previous_season=query.include_previous_season,
            include_fight=query.include_fight,
        )
        role_stats = self.aggregate_by_role(matches, config)
        overview = self.build_overview(matches, role_stats, config)
        return DashenReviewResult(
            overview=overview,
            role_stats=role_stats,
            all_matches=matches,
        )

from __future__ import annotations

import datetime
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from .engine import ROLE_NAMES_CN, ROLE_COLORS
from .requests import DashenReviewResult, ReviewOverview, RoleStats


@dataclass
class TextSection:
    """一个文本分区（类似图2中的"英雄池深度"/"团队配合"等区块）"""
    title: str
    items: List[str]


def _section(title: str, items: List[str]) -> str:
    """生成一个分区的文本：标题 + 列表项"""
    lines = [f"【{title}】"]
    for idx, item in enumerate(items, 1):
        if item:
            lines.append(f"{idx}. {item}")
    return "\n".join(lines)


def _hero_name_from_guid(hero_list: List[Dict[str, Any]]) -> List[tuple]:
    """从英雄数据中提取名字和场次/时间"""
    result = []
    for hero in hero_list[:5]:
        if not isinstance(hero, dict):
            continue
        name = str(hero.get("name") or str(hero.get("hero_guid") or "未知"))
        game_time = int(hero.get("game_time", 0))
        if game_time > 60:
            minutes = game_time // 60
            result.append((name, f"{minutes} 分钟"))
        else:
            result.append((name, str(game_time)))
    return result


def _hero_counts_to_text(hero_counts: Dict[str, Any]) -> List[str]:
    """英雄计数转为文本列表"""
    items = []
    count_list = list(hero_counts.items()) if isinstance(hero_counts, dict) else []
    for key, value in count_list[:8]:
        name = str(key)
        count = int(value) if isinstance(value, (int, float)) else int(value.get("count", 1) if isinstance(value, dict) else 1)
        items.append(f"{name}: {count} 场")
    return items


def render_overview_text(review_result: DashenReviewResult, player_id: str = "") -> str:
    """生成总览部分的文本（对应图2风格）"""
    overview = review_result.overview
    role_stats = review_result.role_stats or {}
    ai_analysis = review_result.ai_analysis or {}

    lines = []

    # 头部信息
    header = f"📊 {player_id or '玩家'} · 近期 {overview.total_matches} 场复盘"
    lines.append(header)
    lines.append("=" * 40)
    lines.append("")

    # 核心数据
    lines.append(f"总胜率：{overview.overall_win_rate:.1f}%")
    lines.append(f"胜/负：{overview.total_wins}/{overview.total_losses}")
    lines.append(f"平均 KDA：{overview.overall_avg_kill:.1f}/{overview.overall_avg_assist:.1f}/{overview.overall_avg_death:.2f}")
    lines.append(f"整体 KDA 值：{overview.overall_kda:.2f}")
    if overview.date_range_desc:
        lines.append(f"时间范围：{overview.date_range_desc}")
    lines.append("")

    # 位置分布
    lines.append(_section(
        "位置分布",
        [
            f"坦克位：{role_stats.get('tank').match_count} 场，胜率 {role_stats['tank'].win_rate:.1f}%，KDA {role_stats['tank'].kda:.2f}" if "tank" in role_stats else "坦克位：暂无数据",
            f"输出位：{role_stats.get('dps').match_count} 场，胜率 {role_stats['dps'].win_rate:.1f}%，KDA {role_stats['dps'].kda:.2f}" if "dps" in role_stats else "输出位：暂无数据",
            f"辅助位：{role_stats.get('healer').match_count} 场，胜率 {role_stats['healer'].win_rate:.1f}%，KDA {role_stats['healer'].kda:.2f}" if "healer" in role_stats else "辅助位：暂无数据",
        ]
    ))
    lines.append("")

    # 常用英雄
    if overview.hero_counts:
        hero_lines = _hero_counts_to_text(overview.hero_counts)
        if hero_lines:
            lines.append(_section("常用英雄 Top", hero_lines))
            lines.append("")

    # AI 总评（支持两种结构：新的锐评风格统一 JSON / 旧的分块结构）
    ai_json = None
    ai_fallback = None
    if isinstance(ai_analysis, dict):
        if "json" in ai_analysis and isinstance(ai_analysis["json"], dict):
            ai_json = ai_analysis["json"]
        elif "fallback_text" in ai_analysis:
            ai_fallback = ai_analysis["fallback_text"]

    if ai_json is not None:
        # 新结构：锐评风格统一 JSON
        rating = str(ai_json.get("score") or "-")
        lines.append(f"⭐ AI 复盘 · 评级：{rating}")
        lines.append("-" * 20)

        general = ai_json.get("general_summary") or ""
        if general and str(general).strip():
            lines.append(f"📝 {general}")
            lines.append("")

        key_to_win = ai_json.get("key_to_win_loss") or ""
        if key_to_win and str(key_to_win).strip():
            lines.append(f"🎯 胜负手：{key_to_win}")
            lines.append("")

        summary = ai_json.get("summary") or ""
        if summary and str(summary).strip():
            lines.append(f"整体观感：{summary}")
            lines.append("")

        red_black = ai_json.get("red_black_list") or {}
        if isinstance(red_black, dict):
            mvp_potg = red_black.get("mvp_or_potg") or ""
            if mvp_potg and str(mvp_potg).strip():
                lines.append(f"💡 关键洞察：{mvp_potg}")
                lines.append("")

            role_cmp = red_black.get("role_comparison") or []
            if isinstance(role_cmp, list) and role_cmp:
                lines.append(_section("位置对比分析", [str(c) for c in role_cmp if str(c).strip()]))
                lines.append("")

            outstanding = red_black.get("outstanding_performance") or ""
            if outstanding and str(outstanding).strip():
                lines.append(f"🔥 突出表现：{outstanding}")
                lines.append("")

        attrs = ai_json.get("attribute_scores") or {}
        if isinstance(attrs, dict) and attrs:
            attr_lines = []
            for key, val in attrs.items():
                key_cn = {
                    "anti_pressure": "抗压能力",
                    "teamwork": "团队协作",
                    "aggressiveness": "进攻性",
                    "match_quality": "对局质量",
                }.get(str(key), str(key))
                attr_lines.append(f"{key_cn}：{val}")
            if attr_lines:
                lines.append(_section("属性评分", attr_lines))
                lines.append("")

        evaluation = ai_json.get("evaluation") or ""
        if evaluation and str(evaluation).strip():
            lines.append(f"针对性评价：{evaluation}")
            lines.append("")

        extra = ai_json.get("extra") or ""
        if extra and str(extra).strip():
            lines.append(f"✨ {extra}")
            lines.append("")

    elif ai_json is None and isinstance(ai_analysis, dict) and ai_analysis.get("overview"):
        # 旧结构：向后兼容（分块 overview/tank/dps/healer）
        overview_ai = ai_analysis.get("overview") or {}
        if overview_ai and "fallback_text" not in overview_ai:
            rating = str(overview_ai.get("player_rating") or "-")
            lines.append(f"⭐ AI 总评 · 评级：{rating}")
            lines.append("-" * 20)

            general = overview_ai.get("general_summary") or ""
            if general:
                lines.append(f"综合评价：{general}")
                lines.append("")

            strengths = overview_ai.get("strength_points") or []
            if isinstance(strengths, list) and strengths:
                lines.append(_section("亮点", [str(s) for s in strengths[:3] if str(s).strip()]))
                lines.append("")

            weaknesses = overview_ai.get("weakness_points") or []
            if isinstance(weaknesses, list) and weaknesses:
                lines.append(_section("待改进", [str(w) for w in weaknesses[:3] if str(w).strip()]))
                lines.append("")

            suggestion = overview_ai.get("improvement_tips") or ""
            if suggestion and str(suggestion).strip():
                lines.append(f"💡 提升建议：{suggestion}")
                lines.append("")

            position_suggestion = overview_ai.get("position_suggestion") or ""
            if position_suggestion and str(position_suggestion).strip():
                lines.append(f"🎯 位置建议：{position_suggestion}")
                lines.append("")

            extra = overview_ai.get("extra_encouragement") or ""
            if extra and str(extra).strip():
                lines.append(f"✨ {extra}")
                lines.append("")
        elif overview_ai and "fallback_text" in overview_ai:
            lines.append(f"AI 分析：{overview_ai['fallback_text']}")
            lines.append("")
    elif ai_fallback is not None:
        lines.append(f"AI 分析：{ai_fallback}")
        lines.append("")

    return "\n".join(lines).strip()


def render_role_analysis_text(review_result: DashenReviewResult, role_type: str, player_id: str = "") -> str:
    """生成单个位置的详细分析文本（坦克/输出/辅助各一份）"""
    role_stats = review_result.role_stats or {}
    ai_analysis = review_result.ai_analysis or {}
    stats = role_stats.get(role_type)
    if not stats:
        return ""

    role_cn = ROLE_NAMES_CN.get(role_type, role_type)
    role_ai = ai_analysis.get(role_type) or {} if isinstance(ai_analysis, dict) else {}

    lines = []

    # 头部
    lines.append(f"🎮 {player_id or '玩家'} · {role_cn}位置分析")
    lines.append("=" * 40)
    lines.append("")

    # 核心数据
    lines.append(f"对局数：{stats.match_count}")
    lines.append(f"胜/负：{stats.win_count}/{stats.loss_count}")
    lines.append(f"胜率：{stats.win_rate:.1f}%")
    lines.append(f"平均 KDA：{stats.avg_kill:.1f}/{stats.avg_assist:.1f}/{stats.avg_death:.2f}")
    lines.append(f"KDA 值：{stats.kda:.2f}")
    lines.append("")

    # 主要英雄
    if stats.heroes:
        hero_texts = []
        for name, meta in _hero_name_from_guid(stats.heroes):
            hero_texts.append(f"{name}: {meta}")
        if hero_texts:
            lines.append(_section("主要英雄", hero_texts))
            lines.append("")

    # AI 分析（支持两种结构：新的锐评风格统一 JSON / 旧的分块结构）
    ai_json = None
    ai_fallback = None
    if isinstance(ai_analysis, dict):
        if "json" in ai_analysis and isinstance(ai_analysis["json"], dict):
            ai_json = ai_analysis["json"]
        elif "fallback_text" in ai_analysis:
            ai_fallback = ai_analysis["fallback_text"]

    if ai_json is not None:
        # 新结构：锐评风格统一 JSON — 从 role_comparison 提取位置信息
        red_black = ai_json.get("red_black_list") or {}
        role_cmp = red_black.get("role_comparison") or [] if isinstance(red_black, dict) else []

        # 尝试从 role_comparison 列表中找到本位置的分析
        position_text = ""
        role_cn_lower = role_cn.lower()
        for item in role_cmp:
            if isinstance(item, str) and role_cn in item:
                position_text = str(item)
                break

        # 位置评级：复用整体 score（因为是单次统一分析）
        score = str(ai_json.get("score") or "-")
        lines.append(f"⭐ AI 位置分析 · 参考评级：{score}")
        lines.append("-" * 20)

        if position_text:
            lines.append(position_text)
            lines.append("")

        outstanding = red_black.get("outstanding_performance") or "" if isinstance(red_black, dict) else ""
        if outstanding and str(outstanding).strip():
            lines.append(f"🔥 突出表现：{outstanding}")
            lines.append("")

        evaluation = ai_json.get("evaluation") or ""
        if evaluation and str(evaluation).strip():
            lines.append(f"针对性评价：{evaluation}")
            lines.append("")

        extra = ai_json.get("extra") or ""
        if extra and str(extra).strip():
            lines.append(f"✨ {extra}")
            lines.append("")

    elif ai_json is None and isinstance(ai_analysis, dict) and ai_analysis.get(role_type):
        # 旧结构：向后兼容
        role_ai_data = ai_analysis.get(role_type) or {}
        if role_ai_data and "fallback_text" not in role_ai_data:
            rating = str(role_ai_data.get("role_rating") or "-")
            lines.append(f"⭐ AI 位置评级：{rating}")
            lines.append("-" * 20)

            summary = role_ai_data.get("role_summary") or ""
            if summary and str(summary).strip():
                lines.append(f"综合评价：{summary}")
                lines.append("")

            hero_perf = role_ai_data.get("hero_performance") or ""
            if hero_perf and str(hero_perf).strip():
                lines.append(f"英雄表现：{hero_perf}")
                lines.append("")

            insight = role_ai_data.get("position_insight") or ""
            if insight and str(insight).strip():
                lines.append(f"打法洞察：{insight}")
                lines.append("")

            pattern = role_ai_data.get("win_loss_pattern") or ""
            if pattern and str(pattern).strip():
                lines.append(f"胜负规律：{pattern}")
                lines.append("")

            suggestion = role_ai_data.get("improvement_suggestion") or ""
            if suggestion and str(suggestion).strip():
                lines.append(f"💡 提升建议：{suggestion}")
                lines.append("")

            extra = role_ai_data.get("extra") or ""
            if extra and str(extra).strip():
                lines.append(f"✨ {extra}")
                lines.append("")
        elif role_ai_data and "fallback_text" in role_ai_data:
            lines.append(f"AI 分析：{role_ai_data['fallback_text']}")
            lines.append("")
    elif ai_fallback is not None:
        lines.append(f"AI 分析：{ai_fallback}")
        lines.append("")

    return "\n".join(lines).strip()


def render_review_texts(review_result: DashenReviewResult, player_id: str = "") -> List[str]:
    """
    生成所有复盘文本（总览 + 每个有数据的位置分析）
    返回多份文本，对应多内容回复
    """
    texts = []

    # 总览
    overview_text = render_overview_text(review_result, player_id)
    if overview_text:
        texts.append(overview_text)

    # 位置分析（按坦克->输出->辅助顺序）
    for role_type in ["tank", "dps", "healer"]:
        if role_type in (review_result.role_stats or {}):
            role_text = render_role_analysis_text(review_result, role_type, player_id)
            if role_text:
                texts.append(role_text)

    return texts


def render_review_replies(
    review_result: DashenReviewResult,
    player_id: str = "",
) -> List[Dict[str, Any]]:
    """
    生成 API / 前端可使用的多内容回复
    返回列表：[{"type": "text", "data": "..."}, ...]
    """
    texts = render_review_texts(review_result, player_id)
    replies = []
    for text in texts:
        replies.append({
            "type": "text",
            "data": text,
        })
    return replies



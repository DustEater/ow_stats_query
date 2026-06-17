from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class DashenReviewQuery:
    """复盘功能查询参数。"""

    customer_token: str = ""
    bnet_id: str = ""
    full_id: str = ""
    icon_url: str = ""
    limit: int = 30
    include_previous_season: bool = True
    include_fight: bool = True
    use_ai: bool = True


@dataclass(frozen=True)
class RoleStats:
    """单个位置（坦克/输出/辅助）的统计数据。"""

    role_type: str
    match_count: int
    win_count: int
    loss_count: int
    avg_kill: float
    avg_assist: float
    avg_death: float
    total_game_time_sec: int
    heroes: list[Dict[str, Any]]

    @property
    def win_rate(self) -> float:
        if self.match_count == 0:
            return 0.0
        return self.win_count / self.match_count * 100.0

    @property
    def kda(self) -> float:
        death = max(self.avg_death, 0.1)
        return (self.avg_kill + self.avg_assist) / death

    def to_dict(self) -> Dict[str, Any]:
        return {
            "role_type": self.role_type,
            "match_count": self.match_count,
            "win_count": self.win_count,
            "loss_count": self.loss_count,
            "win_rate": round(self.win_rate, 1),
            "avg_kill": round(self.avg_kill, 1),
            "avg_assist": round(self.avg_assist, 1),
            "avg_death": round(self.avg_death, 2),
            "kda": round(self.kda, 2),
            "total_game_time_sec": self.total_game_time_sec,
            "heroes": list(self.heroes),
        }


@dataclass(frozen=True)
class ReviewOverview:
    """复盘总览数据。"""

    total_matches: int
    total_wins: int
    total_losses: int
    overall_win_rate: float
    overall_avg_kill: float
    overall_avg_assist: float
    overall_avg_death: float
    overall_kda: float
    date_range_desc: str
    hero_counts: Dict[str, int]
    role_distribution: Dict[str, int]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_matches": self.total_matches,
            "total_wins": self.total_wins,
            "total_losses": self.total_losses,
            "overall_win_rate": round(self.overall_win_rate, 1),
            "overall_avg_kill": round(self.overall_avg_kill, 1),
            "overall_avg_assist": round(self.overall_avg_assist, 1),
            "overall_avg_death": round(self.overall_avg_death, 2),
            "overall_kda": round(self.overall_kda, 2),
            "date_range_desc": self.date_range_desc,
            "hero_counts": dict(self.hero_counts),
            "role_distribution": dict(self.role_distribution),
        }


@dataclass(frozen=True)
class DashenReviewResult:
    """复盘结果数据类。"""

    overview: ReviewOverview
    role_stats: Dict[str, RoleStats]
    all_matches: list[Dict[str, Any]]
    ai_analysis: Optional[Dict[str, Any]] = None

"""Candidate annotations using KaTrain's default point-loss thresholds."""

from dataclasses import dataclass
from math import isfinite

from nightygo.engine import AnalysisMove

# KaTrain defaults to six expected point-loss classes (trainer/eval_thresholds).
_CLASSES = (
    (12.0, "#72216b", "#ffffff"), (6.0, "#cc0000", "#ffffff"),
    (3.0, "#e6661a", "#171717"), (1.5, "#f2f200", "#171717"),
    (0.5, "#abe62e", "#171717"), (float("-inf"), "#1e9600", "#101010"),
)


@dataclass(frozen=True)
class CandidateHint:
    x: int
    y: int
    vertex: str
    fill: str
    ink: str
    best: bool
    uncertain: bool
    label: str

    @classmethod
    def for_move(cls, move: AnalysisMove, size: int, root_score: float | None,
                 child_points: set[str]) -> "CandidateHint | None":
        try:
            x = "ABCDEFGHJKLMNOPQRSTUVWXYZ".index(move.vertex[0])
            y = size - int(move.vertex[1:])
        except (ValueError, IndexError):
            return None  # Pass has no intersection.
        if not (0 <= x < size and 0 <= y < size):
            return None
        fill, ink = "#667381", "#ffffff"
        if root_score is not None and move.score_lead is not None:
            # Both GTP scores use the side-to-play perspective.
            lost = root_score - move.score_lead
            if isfinite(lost):
                _, fill, ink = next(level for level in _CLASSES if lost >= level[0])
        best = move.order == 0
        sgf_point = chr(97 + x) + chr(97 + y)
        uncertain = move.visits < 25 and not best and sgf_point not in child_points
        label = "" if uncertain or move.winrate is None else f"{move.winrate * 100:.0f}%"
        return cls(x, y, move.vertex, fill, ink, best, uncertain, label)

"""Review one chosen SGF line, independent of navigation in the editor."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise

from nightygo.model import BLACK, ReplayPosition
from nightygo.sgf import SgfNode
from nightygo.sgf_session import SgfGameSession


@dataclass(frozen=True)
class ReviewFrame:
    node: SgfNode
    move: int
    replay: ReplayPosition
    to_play: int
    visible: bool


@dataclass(frozen=True)
class ReviewPoint:
    node: SgfNode
    move: int
    white_winrate: float
    swing: float


def _needs_sample(node: SgfNode) -> bool:
    return any(node.values(key) for key in ("B", "W", "AB", "AW", "AE", "PL"))


class GameReview:
    """Keep the selected variation, real move numbers and completed samples."""

    def __init__(self, session: SgfGameSession) -> None:
        self.line = session.path.copy()
        while self.line[-1].children:
            self.line.append(self.line[-1].children[0])
        self._settings = self._root_settings()
        self.total = 1 + sum(_needs_sample(node) for node in self.line[1:])
        self._frames = self._iter_frames(session)
        self.frame: ReviewFrame | None = None
        self.completed = 0
        self.points: list[ReviewPoint] = []
        self._previous: float | None = None

    def _root_settings(self) -> tuple:
        return tuple(tuple(self.line[0].values(key)) for key in ("KM", "RU", "HA", "SZ"))

    def is_valid(self, root: SgfNode) -> bool:
        """A new game, changed rules or a deleted branch invalidates the graph."""
        return (self.line[0] is root and self._settings == self._root_settings()
                and all(any(child is node for child in parent.children)
                        for parent, node in pairwise(self.line)))

    def _iter_frames(self, session: SgfGameSession) -> Iterator[ReviewFrame]:
        move = 0
        for index, (node, game) in enumerate(session.iter_positions(self.line)):
            if index and not _needs_sample(node):
                continue
            played = bool(node.values("B") or node.values("W"))
            move += int(played)
            # A setup edit has no move number: update the baseline for the
            # next swing, without charging the change to the previous player.
            yield ReviewFrame(node, move, game.replay_position(), game.to_play, played or move == 0)

    def advance(self) -> ReviewFrame | None:
        self.frame = next(self._frames, None)
        return self.frame

    def record(self, winrate: float) -> None:
        """Store KataGo's side-to-play win rate from White's perspective."""
        frame = self.frame
        if frame is None or not 0 <= winrate <= 1:
            raise ValueError("Invalid review sample")
        white = 1.0 - winrate if frame.to_play == BLACK else winrate
        if frame.visible:
            if self.points and self.points[-1].move == frame.move:
                self.points.pop()
            swing = abs(white - self._previous) if self._previous is not None and frame.move else 0
            self.points.append(ReviewPoint(frame.node, frame.move, white, swing))
        self._previous = white
        self.completed += 1
        self.frame = None

    @property
    def highlights(self) -> list[ReviewPoint]:
        swings = [p for p in self.points if p.move and round(p.swing, 12) > 0.12]
        return sorted(swings, key=lambda p: -p.swing)[:8]

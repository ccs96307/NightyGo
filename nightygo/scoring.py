"""Run the shared browser and desktop Go estimator with Qt's JavaScript engine."""

import math
from pathlib import Path

from PySide6.QtQml import QJSEngine

from nightygo.model import GoGame


class RuleEstimator:
    def __init__(self) -> None:
        self._engine = QJSEngine()
        source = Path(__file__).parent / "assets" / "go-rules.js"
        if not source.is_file():  # Source checkout, before wheel/release packaging.
            source = Path(__file__).resolve().parents[1] / "web" / "go-rules.js"
        self._estimate = self._engine.importModule(str(source)).property("estimateRulePosition")
        if not self._estimate.isCallable():
            raise RuntimeError(f"Cannot load the Go estimator from {source}")
        self._call = self._engine.evaluate(
            "(fn, board, komi, previous, player) => {"
            "const result = fn(board, komi, previous, player);"
            "result.fightMarks = Array.from(result.fightMarks || []); return result; }"
        )

    def estimate(self, game: GoGame, komi: float) -> dict:
        previous = game.previous_board
        args = [[list(row) for row in game.board], komi if math.isfinite(komi) else 6.5,
                [list(row) for row in previous] if previous else None, game.to_play]
        result = self._call.call([self._estimate, *(self._engine.toScriptValue(arg) for arg in args)])
        if result.isError():
            raise RuntimeError(result.toString())
        return result.toVariant()


def board_markers(estimate: dict, territory: bool, life_and_death: bool) -> list[list]:
    """Build identical high-contrast markers for the widget and QML boards."""
    markers = []
    if territory:
        for point, owner in enumerate(estimate["ownership"]):
            if owner:
                symbol = "■" if abs(owner) == 1 else "○"
                markers.append([point, symbol, "#17202c" if owner > 0 else "#ffffff",
                                "#ffffff" if owner > 0 else "#17202c"])
    if life_and_death:
        for point, dead in enumerate(estimate["deadStones"]):
            if dead:
                markers.append([point, "×", "#ffffff", "#a33243"])
        for point, fight in estimate["fightMarks"]:
            symbol = {"ko": "◇", "seki": "○", "unsettled": "?"}[fight]
            markers.append([point, symbol, "#ffffff", "#554079"])
    return markers

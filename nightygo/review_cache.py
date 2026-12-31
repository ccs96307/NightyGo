"""Bounded, best-effort checkpoints for completed KataGo review samples."""

from __future__ import annotations

from collections import OrderedDict
import json
from pathlib import Path
import re

from PySide6 import QtCore


class ReviewCache:
    """Persist only prefix digests and side-to-play rates, never SGF or model data."""

    def __init__(self, path: Path | None = None, *, limit: int = 2048) -> None:
        self._path = path
        self._limit = limit
        self._dirty = 0
        self._rates: OrderedDict[str, float] = OrderedDict()
        if path is None:
            return
        try:
            with path.open("rb") as source:
                data = source.read(256 * 1024 + 1)
            if len(data) > 256 * 1024:
                return
            rates = json.loads(data)
        except (OSError, ValueError, RecursionError):
            return
        if isinstance(rates, dict):
            for key, rate in list(rates.items())[-limit:]:
                if (re.fullmatch("[0-9a-f]{64}", key)
                        and type(rate) in (int, float) and 0 <= rate <= 1):
                    self._rates[key] = rate

    def get(self, key: str) -> float | None:
        if key not in self._rates:
            return None
        self._rates.move_to_end(key)
        return self._rates[key]

    def put(self, key: str, rate: float) -> None:
        self._rates[key] = rate
        self._rates.move_to_end(key)
        if len(self._rates) > self._limit:
            self._rates.popitem(last=False)
        if self._path is not None:
            self._dirty += 1
            if self._dirty >= 16:
                self.flush()

    def flush(self) -> None:
        """Batch checkpoints; a read-only or full disk must not break analysis."""
        if not self._dirty or self._path is None:
            return
        self._dirty = 0
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        output = QtCore.QSaveFile(str(self._path))
        if not output.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
            return
        data = json.dumps(self._rates, separators=(",", ":")).encode()
        if output.write(data) == len(data):
            output.commit()
        else:
            output.cancelWriting()

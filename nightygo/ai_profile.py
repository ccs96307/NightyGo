"""Portable search settings shared with web/ai-config.js."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PySide6 import QtCore


PROFILE_KEY = "ai/profile"
PROFILE_FORMAT = "nightygo-ai-profile"
VISIT_OPTIONS = (32, 128, 512)
TIME_OPTIONS_MS = (5000, 15000, 30000)


def _reject_constant(value: str) -> None:
    # JSON.parse rejects Python's optional NaN and Infinity extensions.
    raise ValueError(value)


@dataclass(frozen=True)
class AiProfile:
    """The web profile contains no machine-specific model or executable paths."""

    search_visits: int = 128
    max_search_time_ms: int = 15000

    def __post_init__(self) -> None:
        if self.search_visits not in VISIT_OPTIONS:
            raise ValueError("Search visits must be 32, 128, or 512.")
        if self.max_search_time_ms not in TIME_OPTIONS_MS:
            raise ValueError("Search time must be 5, 15, or 30 seconds.")

    def to_json(self) -> str:
        return json.dumps({
            "format": PROFILE_FORMAT,
            "version": 1,
            "searchVisits": self.search_visits,
            "maxSearchTimeMs": self.max_search_time_ms,
        }, indent=2) + "\n"

    @classmethod
    def from_json(cls, text: str) -> AiProfile:
        try:
            data = json.loads(text, parse_constant=_reject_constant)
        except (ValueError, RecursionError) as error:
            raise ValueError("The AI profile is not valid JSON.") from error
        if not isinstance(data, dict):
            raise ValueError("The AI profile must be a JSON object.")
        version = data.get("version")
        if data.get("format") != PROFILE_FORMAT or isinstance(version, bool) or version != 1:
            raise ValueError("Unsupported AI profile format or version.")
        # JSON.parse treats 32.0 and 32 as the same number. Normalize validated
        # numeric inputs before passing them to Qt and KataGo as integer values.
        visits = data.get("searchVisits")
        time = data.get("maxSearchTimeMs")
        return cls(int(visits) if isinstance(visits, float) and visits.is_integer() else visits,
                   int(time) if isinstance(time, float) and time.is_integer() else time)

    @classmethod
    def from_settings(cls, settings: QtCore.QSettings) -> AiProfile:
        text = settings.value(PROFILE_KEY)
        if isinstance(text, str):
            try:
                return cls.from_json(text)
            except ValueError:
                pass
        return cls()

    def save(self, settings: QtCore.QSettings) -> None:
        settings.setValue(PROFILE_KEY, self.to_json())
        settings.sync()
        if settings.status() != QtCore.QSettings.Status.NoError:
            raise OSError("Could not save the AI profile.")

    @classmethod
    def read(cls, path: Path) -> AiProfile:
        # A dropped model file may be hundreds of MB; never load it as text.
        with path.open("rb") as source:
            raw = source.read(65537)
        if len(raw) > 65536:
            raise ValueError("AI profile exceeds 64 KiB.")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeError as error:
            raise ValueError("The AI profile is not valid JSON.") from error
        return cls.from_json(text)

    def write(self, path: Path) -> None:
        output = QtCore.QSaveFile(str(path))
        if not output.open(QtCore.QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(output.errorString())
        data = self.to_json().encode("utf-8")
        if output.write(data) != len(data) or not output.commit():
            raise OSError(output.errorString())

"""Settings for optional cache-backed augmentation."""

import json
import typing
from dataclasses import dataclass
from pathlib import Path

SETTINGS_FILE = Path("AUGMENTATION_SETTINGS.json")


@dataclass
class AugmentationSettings:
    """How confident a Jira match must be before its text is used without a warning."""

    confidence_threshold_warn: str = "medium"

    @classmethod
    def load(cls: typing.Any, path: Path = SETTINGS_FILE) -> typing.Any:
        if not path.exists():
            return cls()

        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError(f"Augmentation settings file must contain a JSON object: {path}")
        return cls(confidence_threshold_warn=str(data.get("confidence_threshold_warn", "medium")).lower())

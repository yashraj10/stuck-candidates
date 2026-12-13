"""Load the settings file: column names and date formats."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "config" / "default.json"


class ConfigError(Exception):
    """The settings file is missing or unusable. The message is shown to the user."""


def load_config(path: Optional[str] = None) -> dict:
    """Read the given settings file, or config/default.json when no path is given."""
    config_path = Path(path) if path else DEFAULT_CONFIG
    try:
        with open(config_path, encoding="utf-8") as f:
            config = json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError(
            f"The settings file {config_path} is not valid JSON (problem on line {e.lineno})."
        ) from None
    except FileNotFoundError:
        raise ConfigError(f"Could not find the settings file {config_path}.") from None
    except (OSError, UnicodeDecodeError):
        raise ConfigError(f"Could not read the settings file {config_path}.") from None
    _check_shape(config, config_path)
    return config


def _check_shape(config: object, config_path: Path) -> None:
    """Fail early with a plain message rather than a crash deep in the reader."""
    ok = (
        isinstance(config, dict)
        and isinstance(config.get("columns"), dict)
        and all(
            isinstance(aliases, list) and all(isinstance(a, str) for a in aliases)
            for aliases in config["columns"].values()
        )
        and isinstance(config.get("date_formats"), list)
        and all(isinstance(f, str) for f in config["date_formats"])
    )
    if not ok:
        raise ConfigError(
            f"The settings file {config_path} needs a 'columns' section (lists of column names) "
            "and a 'date_formats' list."
        )

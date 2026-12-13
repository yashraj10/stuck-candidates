"""Load the settings file: column names, date formats and the stuck rules per status."""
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
        with open(config_path, encoding="utf-8-sig") as f:  # Notepad may save a byte order mark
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
    _check_stages(config, config_path)
    _check_emails(config, config_path)
    return config


def text_key(text: str) -> str:
    """How names, emails, jobs, managers and statuses are compared: case and spacing ignored."""
    return " ".join(text.split()).casefold()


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


def _check_emails(config: dict, config_path: Path) -> None:
    """Both settings may be left out; when present they must be text. Bad addresses are reported in the summary."""
    if not isinstance(config.get("office_manager_email", ""), str):
        raise ConfigError(
            f"The settings file {config_path} needs 'office_manager_email' to be an email address in quotes, or \"\"."
        )
    emails = config.get("manager_emails", {})
    if not isinstance(emails, dict) or not all(isinstance(v, str) for v in emails.values()):
        raise ConfigError(
            f"The settings file {config_path} needs 'manager_emails' to list each hiring manager's name "
            'with their email address, like {"Dana Wu": "dana.wu@example.com"}.'
        )


def _is_whole(value: object, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _check_stages(config: dict, config_path: Path) -> None:
    """Check the stuck rules, naming the stage at fault so the file is easy to fix."""
    if not _is_whole(config.get("default_min_days"), 1):
        raise ConfigError(
            f"The settings file {config_path} needs 'default_min_days' to be a whole number of days, 1 or more."
        )
    stages = config.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ConfigError(f"The settings file {config_path} needs a 'stages' list, one entry per status.")
    seen = set()
    for n, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict) or not isinstance(stage.get("status"), str) or not stage["status"].strip():
            raise ConfigError(f"Stage {n} in the settings file {config_path} needs a 'status' name.")
        problem = _stage_problem(stage)
        if text_key(stage["status"]) in seen:
            problem = "it is listed more than once"
        seen.add(text_key(stage["status"]))
        if problem:
            raise ConfigError(
                f"The settings file {config_path} has a problem with the '{stage['status']}' stage: {problem}."
            )


def _stage_problem(stage: dict) -> str:
    if "closed" in stage:
        return "" if stage["closed"] is True else "'closed' can only be true"
    if not _is_whole(stage.get("min_days"), 0):
        return "'min_days' must be a whole number of days, 0 or more"
    for key in ("reason", "action"):
        if not isinstance(stage.get(key), str) or not stage[key].strip():
            return f"it needs a '{key}' sentence"
    if not isinstance(stage.get("flag_without_date", False), bool):
        return "'flag_without_date' must be true or false"
    return ""

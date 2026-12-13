"""Load the settings file: column names, date formats and the stuck rules per status."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Optional

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "default.json"  # backend/config/default.json
RULE_KEYS = ("status", "min_days", "closed", "flag_without_date", "action")  # what the Rules screen may send per stage
RULES_SOURCE = "The Rules screen"  # how messages about rules sent from the page name where they came from


class ConfigError(Exception):
    """The settings file is missing or unusable. The message is shown to the user."""


def load_config(path: Optional[str] = None) -> dict:
    """Read the given settings file, or backend/config/default.json when no path is given."""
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
    _check_stages(config, f"The settings file {config_path}")
    _check_emails(config, config_path)
    return config


def apply_rules(config: dict, rules: object) -> dict:
    """The settings with rules from the Rules screen laid over them, checked like a settings file.

    `rules` is {"stages": [{"status", "min_days", "closed", "flag_without_date", "action"}, ...],
    "default_min_days": N}; either part may be left out. Each stage is matched to the settings by name (case and
    spacing ignored), or added when it is new. Stages not sent, each stage's reason, and everything else keep their
    settings. Raises ConfigError with a plain message.
    """
    if not isinstance(rules, dict) or not set(rules) <= {"stages", "default_min_days"}:
        raise ConfigError(f"{RULES_SOURCE} sent rules in a form the tool does not know; open it and try again.")
    merged = copy.deepcopy(config)
    if "default_min_days" in rules:
        merged["default_min_days"] = rules["default_min_days"]
    sent = rules.get("stages", [])
    if not isinstance(sent, list):
        raise ConfigError(f"{RULES_SOURCE} needs a 'stages' list, one entry per status.")
    where = {text_key(stage["status"]): n for n, stage in enumerate(merged["stages"])}
    seen: set[str] = set()
    for n, stage in enumerate(sent, start=1):
        if not isinstance(stage, dict) or not isinstance(stage.get("status"), str) or not stage["status"].strip():
            raise ConfigError(f"Stage {n} on the Rules screen needs a 'status' name.")
        key, unknown = text_key(stage["status"]), sorted(set(stage) - set(RULE_KEYS))
        if unknown:
            problem = f"'{unknown[0]}' is not a rule the tool knows"
        elif key in seen:
            problem = "it is listed more than once"
        elif not isinstance(stage.get("closed", False), bool):
            problem = "'closed' must be true or false"
        else:
            problem = ""
        if problem:
            raise ConfigError(f"{RULES_SOURCE} has a problem with the '{stage['status'].strip()}' stage: {problem}.")
        seen.add(key)
        base = merged["stages"][where[key]] if key in where else {"status": " ".join(stage["status"].split())}
        if stage.get("closed"):
            new = {"status": base["status"], "closed": True}
        else:  # the reason sentence stays the settings' own; a stage that had none gets a plain one
            new = {k: v for k, v in base.items() if k != "closed"}
            new.setdefault("reason", open_reason(new["status"]))
            new.update({k: stage[k] for k in ("min_days", "flag_without_date", "action") if k in stage})
        if key in where:
            merged["stages"][where[key]] = new
        else:
            merged["stages"].append(new)
    _check_stages(merged, RULES_SOURCE)
    return merged


def open_reason(status: str) -> str:
    """The reason for a stage with no reason sentence of its own: a status the settings do not list, or one added or
    switched back on from the Rules screen. It names no length of time; the days are shown beside it."""
    return f"Still in '{status}'"


def rules_of(config: dict) -> dict:
    """The rules part of the settings, in the form the Rules screen sends (see apply_rules)."""
    return {
        "stages": [
            {"status": stage["status"], "closed": True} if stage.get("closed") else
            {"status": stage["status"], "min_days": stage["min_days"], "closed": False,
             "flag_without_date": bool(stage.get("flag_without_date")), "action": stage["action"]}
            for stage in config["stages"]
        ],
        "default_min_days": config["default_min_days"],
    }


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


MAX_DAYS = 365  # the most days a stage may wait; the Rules screen allows the same 1 to 365


def _is_days(value: object) -> bool:
    """A whole number of days from 1 to MAX_DAYS (true and false are not numbers here)."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= MAX_DAYS


def _check_stages(config: dict, source: str) -> None:
    """Check the stuck rules, naming the stage at fault so the file is easy to fix.

    `source` begins each message: "The settings file <path>", or RULES_SOURCE for rules sent from the page.
    """
    if not _is_days(config.get("default_min_days")):
        raise ConfigError(f"{source} needs 'default_min_days' to be a whole number of days from 1 to {MAX_DAYS}.")
    stages = config.get("stages")
    if not isinstance(stages, list) or not stages:
        raise ConfigError(f"{source} needs a 'stages' list, one entry per status.")
    seen = set()
    for n, stage in enumerate(stages, start=1):
        if not isinstance(stage, dict) or not isinstance(stage.get("status"), str) or not stage["status"].strip():
            raise ConfigError(f"Stage {n} in {source[:1].lower()}{source[1:]} needs a 'status' name.")
        problem = _stage_problem(stage)
        if text_key(stage["status"]) in seen:
            problem = "it is listed more than once"
        seen.add(text_key(stage["status"]))
        if problem:
            raise ConfigError(f"{source} has a problem with the '{stage['status']}' stage: {problem}.")


def _stage_problem(stage: dict) -> str:
    if "closed" in stage:
        return "" if stage["closed"] is True else "'closed' can only be true"
    if not _is_days(stage.get("min_days")):
        return f"'min_days' must be a whole number of days from 1 to {MAX_DAYS}"
    for key in ("reason", "action"):
        if not isinstance(stage.get(key), str) or not stage[key].strip():
            return f"it needs a '{key}' sentence"
    if not isinstance(stage.get("flag_without_date", False), bool):
        return "'flag_without_date' must be true or false"
    return ""

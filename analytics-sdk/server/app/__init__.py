"""Loads settings from the first .env found. Variables already set in the shell win."""
import os
from pathlib import Path


def load_env(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().removeprefix("export ")
        name, separator, value = line.partition("=")
        if separator and not line.startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def _find_env() -> Path | None:
    explicit = os.environ.get("ANALYTICS_ENV_FILE")
    if explicit is not None:
        return Path(explicit) if explicit else None
    # server/, analytics-sdk/ and the project folder above it
    return next((p / ".env" for p in list(Path(__file__).resolve().parents)[1:4] if (p / ".env").is_file()), None)


if found := _find_env():
    load_env(found)

"""Settings come from environment variables; a local .env file is loaded if present."""

import os
from dataclasses import dataclass
from pathlib import Path


def load_dotenv(path: str = ".env") -> None:
    file = Path(path)
    if not file.exists():
        return
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            os.environ.setdefault(name.strip(), value.strip().strip("'\""))


DEFAULT_BACKUPS = "gemini-3.6-flash,gemini-3.5-flash-lite"


@dataclass(frozen=True)
class Config:
    database_url: str
    sheet_id: str
    google_credentials: str
    gemini_api_key: str
    gemini_model: str = "gemini-3.8-flash"
    # Tried in order when the main model is overloaded
    gemini_backup_models: tuple[str, ...] = ("gemini-3.6-flash", "gemini-3.5-flash-lite")
    github_token: str = ""
    max_companies: int = 10  # per run, so one run can't use up the free LLM quota
    max_minutes: int = 18  # stop starting new companies after this
    max_attempts: int = 3
    reuse_signals_hours: int = 24


def load_config() -> Config:
    load_dotenv()
    needed = ["DATABASE_URL", "SHEET_ID", "GOOGLE_SERVICE_ACCOUNT_JSON", "GEMINI_API_KEY"]
    missing = [name for name in needed if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"Missing settings: {', '.join(missing)}. See .env.example.")
    return Config(
        database_url=os.environ["DATABASE_URL"],
        sheet_id=os.environ["SHEET_ID"],
        google_credentials=os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"],
        gemini_api_key=os.environ["GEMINI_API_KEY"],
        gemini_model=os.environ.get("GEMINI_MODEL") or "gemini-3.8-flash",
        gemini_backup_models=tuple(
            name.strip()
            for name in (os.environ.get("GEMINI_BACKUP_MODELS") or DEFAULT_BACKUPS).split(",")
        ),
        github_token=os.environ.get("GITHUB_TOKEN", ""),
        max_companies=int(os.environ.get("MAX_COMPANIES") or 10),
    )

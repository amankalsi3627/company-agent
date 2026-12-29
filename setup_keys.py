"""Asks for the two private keys and saves them in .env on this computer only."""

import os
import re
from pathlib import Path

ENV = Path(__file__).with_name(".env")
SHEET_ID = "1CWw1d18ToBoCZlj6neKcY-KL50MMMAc5vU1tpSMMC-A"


def clean_database_url(text: str) -> str | None:
    """Neon sometimes copies a whole psql '...' command; keep only the link."""
    found = re.search(r"postgres(?:ql)?://[^\s'\"]+:[^\s'\"@]+@[^\s'\"]+/[^\s'\"]+", text)
    return found[0] if found and "****" not in found[0] else None


def clean_gemini_key(text: str) -> str | None:
    text = text.strip().strip("'\"").removeprefix("GEMINI_API_KEY=")
    return text if re.fullmatch(r"[A-Za-z0-9_.\-]{20,}", text) else None


def ask(title: str, clean, problem: str) -> str:
    while True:
        print(f"\n{title}")
        value = clean(input("Paste here (right-click or Ctrl+V), then press Enter: "))
        os.system("cls" if os.name == "nt" else "clear")  # don't leave the key on screen
        if value:
            print("Saved that one.")
            return value
        print(problem)


def main() -> None:
    if ENV.exists() and input(".env already exists. Replace it? (y/n): ").strip().lower() != "y":
        return
    keys = [p.name for p in ENV.parent.glob("*.json")]
    if len(keys) != 1:
        raise SystemExit(f"Expected one Google key (.json) in this folder, found {len(keys)}.")
    database = ask(
        "1 of 2: Neon connection string (Neon tab > company-agent > Connect > copy)",
        clean_database_url,
        "That isn't a full connection string. It starts with postgresql:// and the password "
        "must not be hidden as stars.",
    )
    gemini = ask(
        "2 of 2: Gemini API key (AI Studio tab > Copy key)",
        clean_gemini_key,
        "That doesn't look like a Gemini key. Click Copy key and try again.",
    )
    ENV.write_text(
        f"DATABASE_URL={database}\nGEMINI_API_KEY={gemini}\nSHEET_ID={SHEET_ID}\n"
        f"GOOGLE_SERVICE_ACCOUNT_JSON={keys[0]}\nGEMINI_MODEL=gemini-3.8-flash\n",
        encoding="utf-8",
    )
    print("Your settings are saved in .env on this computer.")


if __name__ == "__main__":
    main()

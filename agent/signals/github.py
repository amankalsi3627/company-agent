"""Engineering activity from the public GitHub API.

Only an account linked from the company's own homepage is used. Searching GitHub by company
name would often find a different organisation with the same name.
"""

import re
from collections import Counter
from datetime import UTC, datetime, timedelta

import httpx

from agent.models import Signal

AI_WORDS = re.compile(r"\b(ai|ml|llm|gpt|machine[ -]learning|automation|agents?)\b", re.I)


def summarise(login: str, total: int, repos: list[dict], now: datetime) -> str:
    recent = [
        r for r in repos
        if datetime.fromisoformat(r["pushed_at"] or "1970-01-01T00:00:00Z")
        > now - timedelta(days=90)
    ]  # fmt: skip
    languages = Counter(r["language"] for r in repos if r["language"]).most_common(4)
    ai = [
        r["name"] for r in repos
        if AI_WORDS.search(" ".join([r["name"].replace("_", " "), r["description"] or "",
                                     *r.get("topics", [])]))
    ]  # fmt: skip
    lines = [
        f"GitHub account {login} has {total} public repositories.",
        f"{len(recent)} of the {len(repos)} most recently updated were changed in the last 90 days.",
    ]
    if languages:
        lines.append("Main languages: " + ", ".join(name for name, _ in languages) + ".")
    lines.append(
        "Repositories that mention AI or automation: " + (", ".join(ai[:8]) or "none") + "."
    )
    return "\n".join(lines)


def collect_github(login: str | None, http: httpx.Client, token: str = "") -> Signal:
    if not login:
        reason = "No GitHub account linked from the homepage"
        return Signal(kind="github", status="empty", error=reason)
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    api, page = f"https://api.github.com/users/{login}", f"https://github.com/{login}"
    try:
        account = http.get(api, headers=headers).raise_for_status().json()
        repos = (
            http.get(f"{api}/repos", params={"sort": "pushed", "per_page": 30}, headers=headers)
            .raise_for_status()
            .json()
        )
        text = summarise(login, account["public_repos"], repos, datetime.now(UTC))
    except (httpx.HTTPError, KeyError, ValueError) as error:
        return Signal(kind="github", status="failed", url=page, error=str(error)[:200])
    return Signal(kind="github", status="ok", url=page, text=text)

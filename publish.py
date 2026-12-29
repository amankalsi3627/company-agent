"""Send this project to GitHub, store the private keys as GitHub secrets, and start a run.

Run it with push.bat. Keys go straight from this computer to your repository's encrypted
secrets. They are never printed, committed, or passed on a command line.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = "amankalsi3627/company-agent"
ROOT = Path(__file__).parent
PRIVATE = re.compile(r"(^|/)\.env$|\.json$|^\.venv/", re.I)
PLACES = {
    "git": ["%ProgramFiles%/Git/cmd/git.exe", "%LocalAppData%/Programs/Git/cmd/git.exe"],
    "gh": ["%ProgramFiles%/GitHub CLI/gh.exe", "%LocalAppData%/Programs/GitHub CLI/gh.exe"],
}
PACKAGES = {"git": "Git.Git", "gh": "GitHub.cli"}


def find(tool: str) -> str | None:
    known = [os.path.expandvars(p) for p in PLACES[tool]]
    return shutil.which(tool) or next((p for p in known if Path(p).exists()), None)


def need(tool: str) -> str:
    if path := find(tool):
        return path
    if shutil.which("winget") and yes(f"Install {PACKAGES[tool]} from the official source?"):
        subprocess.run(
            ["winget", "install", "--exact", "--id", PACKAGES[tool], "--source", "winget"]
        )
        if path := find(tool):
            return path
    raise SystemExit(f"{PACKAGES[tool]} is needed. Install it, then run this again.")


def yes(question: str) -> bool:
    return input(f"{question} (y/n): ").strip().lower() == "y"


def run(*command: str, **options) -> subprocess.CompletedProcess:
    result = subprocess.run(command, cwd=ROOT, text=True, **options)
    if result.returncode:
        detail = (result.stderr or "").strip()
        raise SystemExit(f"This step failed: {Path(command[0]).stem} {command[1]}\n{detail}")
    return result


def read_secrets() -> dict[str, str]:
    settings = dict(
        line.split("=", 1)
        for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.startswith("#")
    )
    names = ["DATABASE_URL", "GEMINI_API_KEY", "SHEET_ID", "GOOGLE_SERVICE_ACCOUNT_JSON"]
    secrets = {name: settings.get(name, "").strip() for name in names}
    if missing := [name for name, value in secrets.items() if not value]:
        raise SystemExit(f"Missing in .env: {', '.join(missing)}")
    key_file = ROOT / secrets["GOOGLE_SERVICE_ACCOUNT_JSON"]
    secrets["GOOGLE_SERVICE_ACCOUNT_JSON"] = key_file.read_text(encoding="utf-8")
    return secrets


def commit(git: str) -> None:
    if not (ROOT / ".git").exists():
        run(git, "init", "-q", "-b", "main")
        run(git, "remote", "add", "origin", f"https://github.com/{REPO}.git")
    user = REPO.split("/")[0]
    run(git, "config", "--local", "user.name", user)
    run(git, "config", "--local", "user.email", f"{user}@users.noreply.github.com")
    run(git, "-c", "core.safecrlf=false", "add", "-A")
    files = run(git, "ls-files", capture_output=True).stdout.splitlines()
    if private := [name for name in files if PRIVATE.search(name)]:
        raise SystemExit(f"Stopped: private files would be included: {private}. Nothing was sent.")
    if subprocess.run([git, "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
        run(git, "commit", "-q", "-m", "Update company intelligence agent")


def main() -> None:
    git, gh = need("git"), need("gh")
    # Just-installed tools aren't on this window's PATH yet, and gh needs to find git.
    os.environ["PATH"] = os.pathsep.join([str(Path(git).parent), os.environ["PATH"]])
    commit(git)
    signed_in = subprocess.run([gh, "auth", "status"], capture_output=True).returncode == 0
    if not signed_in:
        print("\nSign in to GitHub: copy the code shown below into the page that opens.")
        run(gh, "auth", "login", "--hostname", "github.com", "--git-protocol", "https",
            "--web", "--scopes", "workflow")  # fmt: skip
    run(gh, "auth", "setup-git")

    if yes(f"\nSave your 4 private keys as encrypted secrets in {REPO}?"):
        for name, value in read_secrets().items():
            run(gh, "secret", "set", name, "--repo", REPO, input=value, capture_output=True)
            print(f"  saved {name}")

    print("\nSending the code...")
    run(git, "push", "-u", "origin", "main")
    run(gh, "workflow", "run", "pipeline.yml", "--repo", REPO)
    print(f"\nFinished. Watch it run: https://github.com/{REPO}/actions")


if __name__ == "__main__":
    try:
        main()
    except FileNotFoundError as error:
        sys.exit(f"File not found: {error.filename}")

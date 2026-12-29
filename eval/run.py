"""Compare the agent's verdicts with your own labels: python -m eval.run

1. Fill eval/labels.csv BEFORE looking at the agent's answers. `expected` is one of
   strong, possible, poor, not_enough_info.
2. Put the same companies in the Sheet and let the pipeline judge them.
3. Run this and paste the result in the README.
"""

import csv
import os
import sys
from pathlib import Path

from agent.companies import identify
from agent.config import load_dotenv
from agent.db import Store

FITS = {"strong", "possible", "poor", "not_enough_info"}


def compare(labels: list[dict], verdicts: dict[str, dict]) -> str:
    lines, right, judged = ["| Company | Expected | Agent | Confidence |", "|---|---|---|---|"], 0, 0
    for label in labels:
        expected = label["expected"].strip().lower()
        if expected not in FITS:
            raise SystemExit(f"{label['company']}: expected must be one of {sorted(FITS)}")
        company = identify(label["company"], label["website"])
        got = verdicts.get(company.key) if company else None
        if not got or not got["fit"]:
            lines.append(f"| {label['company']} | {expected} | not judged yet | |")
            continue
        judged += 1
        right += got["fit"] == expected
        lines.append(
            f"| {label['company']} | {expected} | {got['fit']} | {got['confidence']:.0%} |"
        )
    return "\n".join([*lines, "", f"Matched {right} of {judged} judged companies."])


if __name__ == "__main__":
    load_dotenv()
    with Path(__file__).with_name("labels.csv").open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    if not rows:
        sys.exit("eval/labels.csv is empty. Add your own labels first.")
    saved = {c["key"]: c for c in Store(os.environ["DATABASE_URL"]).list_companies()}
    print(compare(rows, saved))

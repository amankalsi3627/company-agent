"""Google Sheets: the list of companies comes in here and verdicts go back out."""

import json
from dataclasses import dataclass
from pathlib import Path

import gspread

from agent.companies import Company, identify

HEADERS = ["company", "website", "status", "fit", "confidence", "evidence", "question",
           "updated_at"]  # fmt: skip


@dataclass(frozen=True)
class Row:
    number: int
    company: Company
    status: str


def parse_rows(values: list[list[str]]) -> list[Row]:
    columns = find_columns(values)
    rows = []
    for number, cells in enumerate(values[1:], start=2):

        def cell(name, cells=cells):
            index = columns.get(name)
            return cells[index] if index is not None and index < len(cells) else ""

        company = identify(cell("company"), cell("website"))
        if company:
            rows.append(Row(number, company, cell("status").strip().lower()))
    return rows


def find_columns(values: list[list[str]]) -> dict[str, int]:
    header = [h.strip().lower() for h in values[0]] if values else []
    if "company" not in header or "website" not in header:
        raise ValueError("The first row of the Sheet needs 'company' and 'website' headings")
    return {name: header.index(name) for name in HEADERS if name in header}


class Sheet:
    def __init__(self, credentials: str, sheet_id: str):
        raw = credentials.strip()
        info = json.loads(raw if raw.startswith("{") else Path(raw).read_text(encoding="utf-8"))
        client = gspread.service_account_from_dict(
            info,
            scopes=["https://www.googleapis.com/auth/spreadsheets"],
            http_client=gspread.BackOffHTTPClient,  # waits and retries on API limits
        )
        self.tab = client.open_by_key(sheet_id).sheet1

    def read(self) -> list[Row]:
        return parse_rows(self._values())

    def _values(self) -> list[list[str]]:
        values = self.tab.get_all_values()
        columns = find_columns(values)
        missing = [h for h in HEADERS if h not in columns]
        if missing:
            start = len(values[0])
            if self.tab.col_count < start + len(missing):
                self.tab.add_cols(start + len(missing) - self.tab.col_count)
            self.tab.update([missing], gspread.utils.rowcol_to_a1(1, start + 1), raw=True)
            values[0] = values[0] + missing
        return values

    def write(self, key: str, fields: dict[str, str]) -> None:
        """Update every row for this company.

        Rows are looked up again right before writing, because someone may have sorted the
        Sheet or added rows while we were researching.
        """
        values = self._values()
        columns = find_columns(values)
        updates = [
            {
                "range": gspread.utils.rowcol_to_a1(row.number, columns[name] + 1),
                "values": [[str(value)[:45000]]],
            }
            for row in parse_rows(values)
            if row.company.key == key
            for name, value in fields.items()
        ]
        if updates:
            # RAW: text from websites is stored as plain text and can never run as a formula.
            self.tab.batch_update(updates, value_input_option="RAW")

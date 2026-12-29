"""The real Sheet class on a small in-memory grid that behaves like a gspread worksheet."""

from gspread.utils import a1_range_to_grid_range

from agent.sheets import Sheet


class FakeTab:
    def __init__(self, grid):
        self.grid, self.col_count, self.modes = grid, 26, []

    def get_all_values(self):
        return [list(row) for row in self.grid]

    def update(self, values, start, raw):
        self.batch_update([{"range": start, "values": values}], "RAW" if raw else "")

    def batch_update(self, updates, value_input_option):
        self.modes.append(value_input_option)
        for u in updates:
            box = a1_range_to_grid_range(u["range"])
            row = self.grid[box["startRowIndex"]]
            for offset, value in enumerate(u["values"][0]):
                column = box["startColumnIndex"] + offset
                row.extend([""] * (column + 1 - len(row)))
                row[column] = value


def test_adds_headings_and_writes_to_the_right_row_after_a_sort():
    sheet = Sheet.__new__(Sheet)
    sheet.tab = FakeTab([["company", "website"], ["Beta", "b.com"], ["Acme", "a.com"]])
    key = sheet.read()[1].company.key
    sheet.tab.grid[1:] = reversed(sheet.tab.grid[1:])  # someone sorts the Sheet mid-run
    sheet.write(key, {"status": "done", "evidence": "=1+1"})
    grid = sheet.tab.grid
    assert grid[0][2:] == ["status", "fit", "confidence", "evidence", "question", "updated_at"]
    assert grid[1][0] == "Acme" and grid[1][2] == "done" and grid[1][5] == "=1+1"
    assert grid[2] == ["Beta", "b.com"]
    assert set(sheet.tab.modes) == {"RAW"}

"""Sheets that a person fills in with Excel."""
import csv
from pathlib import Path


def write_sheet(path, columns, rows):
    with Path(path).open("w", encoding="utf-8-sig", newline="") as file:       # opens in Excel
        sheet = csv.writer(file)
        sheet.writerow(columns)
        # A cell that starts like a formula would run in a spreadsheet.
        sheet.writerows([["'" + cell if cell.startswith(("=", "+", "-", "@")) else cell for cell in row]
                         for row in rows])


def read_sheet(path):
    """(row number, row) with spaces and stray apostrophes taken off each cell."""
    with Path(path).open(encoding="utf-8-sig", newline="") as file:
        for number, row in enumerate(csv.DictReader(file), 2):
            yield number, {k: (v or "").strip(" '\t") for k, v in row.items() if k}

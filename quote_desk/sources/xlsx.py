"""Excel RFQs: every visible sheet's rows, values rather than formulas."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import openpyxl


@dataclass
class SheetContent:
    text: str
    rows: List[tuple] = field(default_factory=list)


def read_xlsx(path: Path) -> SheetContent:
    wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
    rows, texts = [], []
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue
            for row in ws.iter_rows(values_only=True):
                rows.append(row)
                texts.append(" ".join(str(c) for c in row if c is not None))
    finally:
        wb.close()
    return SheetContent(text="\n".join(texts), rows=rows)

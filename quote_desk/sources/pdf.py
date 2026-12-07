"""PDF RFQs with a text layer. Scanned PDFs have no text and are sent to review."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import pdfplumber


@dataclass
class PdfContent:
    text: str
    rows: List[list] = field(default_factory=list)   # every table row, all pages, in order


def read_pdf(path: Path) -> PdfContent:
    texts, rows = [], []
    with pdfplumber.open(str(path)) as pdf:
        for page in pdf.pages:
            texts.append(page.extract_text() or "")
            for table in page.extract_tables():
                rows.extend(table)
    return PdfContent(text="\n".join(texts), rows=rows)

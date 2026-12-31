"""Opening downloaded PDFs safely."""

import io
from collections.abc import Generator
from contextlib import contextmanager

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pdfplumber.utils.exceptions import PdfminerException

# A corrupt PDF, or an HTML error page saved as .pdf, raises PdfminerException
# when opened; damaged pages can raise PDFException or ValueError mid-parse.
PDF_ERRORS = (PdfminerException, PDFException, ValueError)

# Most insurer PDFs draw full grid lines around every cell.
GRID_TABLE_SETTINGS = {
    "vertical_strategy": "lines",
    "horizontal_strategy": "lines",
    "snap_tolerance": 4,
}


@contextmanager
def open_pdf(pdf_bytes: bytes) -> Generator[pdfplumber.PDF]:
    """`with open_pdf(data) as pdf:` for bytes already in memory."""
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        yield pdf

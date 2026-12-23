"""Text from a PDF filing. Pages that are only a picture are read with Tesseract,
when that program is installed. Such text is marked, because a scan can turn a 1
into a 7."""
import re
import shutil
import subprocess
from pathlib import Path

FEW = 25              # characters on a page. Fewer means that it is a picture
DOTS = 300            # per inch, what Tesseract was trained on
MOST_PAGES = 600
MOST_SCANS = 60       # pictures are slow to read


class CannotRead(ValueError):
    pass


def read_pdf(path):
    """(text, was any page read from a picture, was the end left out)."""
    import pypdfium2 as pdfium  # slow to load, so only when needed
    try:
        document = pdfium.PdfDocument(Path(path))
    except pdfium.PdfiumError as problem:
        raise CannotRead(f"this PDF cannot be opened: {problem}") from None
    try:
        pages, scans = [], 0
        for number in range(min(len(document), MOST_PAGES)):
            page = document[number]
            text = page.get_textpage().get_text_bounded()
            if len(re.sub(r"\s", "", text)) < FEW and scans < MOST_SCANS and _has_picture(page, pdfium):
                text, scans = _ocr(page), scans + 1
            text = tidy_lines(text)
            # A long report is quoted by page (Section 9.4), so each page starts with its number.
            pages.append(f"[page {number + 1}]\n{text}" if text and len(document) > 1 else text)
        text = "\n\n".join(p for p in pages if p)
        if not text:
            raise CannotRead("this PDF holds no text")
        return text, scans > 0, len(document) > MOST_PAGES or scans == MOST_SCANS
    finally:
        document.close()


def tidy_lines(text):
    """Joins the lines of a paragraph, which a PDF breaks at the edge of the page."""
    lines = [" ".join(line.split()) for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out = []
    for line in lines:
        if out and out[-1] and line and len(out[-1]) > 60 and not re.search(r"[.!?:;।]$", out[-1]) and (
                line[0].islower() or line[0].isdigit() or out[-1].endswith((",", "-"))):
            out[-1] += " " + line
        else:
            out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _has_picture(page, pdfium):
    return any(True for _ in page.get_objects(filter=[pdfium.raw.FPDF_PAGEOBJ_IMAGE], max_depth=3))


def _ocr(page):
    program = shutil.which("tesseract")
    if not program:
        raise CannotRead("this PDF is a scan. Install Tesseract to read it: "
                         "https://tesseract-ocr.github.io/tessdoc/Installation.html")
    picture = page.render(scale=DOTS / 72, grayscale=True).to_numpy()
    picture = picture[:, :, 0] if picture.ndim == 3 else picture
    header = f"P5 {picture.shape[1]} {picture.shape[0]} 255\n".encode()
    done = subprocess.run([program, "stdin", "stdout", "--dpi", str(DOTS)], input=header + picture.tobytes(),
                          capture_output=True, timeout=120, check=False)
    if done.returncode:
        raise CannotRead(f"Tesseract failed: {done.stderr.decode(errors='replace')[:200]}")
    return done.stdout.decode("utf-8", errors="replace")

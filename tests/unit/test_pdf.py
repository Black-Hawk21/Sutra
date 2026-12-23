"""PDF filings. The files are made here, so nothing real is stored."""
import shutil

import pytest
from conftest import ist

from sutra.connectors.pdf import tidy_lines
from sutra.connectors.text import TextIntake

LINES = ["Example Motors Limited informs the exchange of its results for the quarter",
         "ended 30 June 2026. Revenue grew 10% from a year earlier to Rs 2,100 crore.", "", "Yours faithfully, Company Secretary"]


def make_pdf(path, lines=LINES, picture=None):
    """The smallest PDF that holds some lines of text, or one grey picture."""
    if picture is None:
        text = "BT /F1 12 Tf 14 TL 50 780 Td " + " ".join(
            "({}) Tj T*".format(line.replace("(", "\\(").replace(")", "\\)")) for line in lines) + " ET"
        page, body = "/Font << /F1 5 0 R >>", text.encode()
        extra = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    else:
        high, wide = picture.shape
        page, body = "/XObject << /I 5 0 R >>", b"q 595 0 0 842 0 0 cm /I Do Q"
        data = picture.tobytes()
        extra = (f"<< /Type /XObject /Subtype /Image /Width {wide} /Height {high} /ColorSpace /DeviceGray "
                 f"/BitsPerComponent 8 /Length {len(data)} >>\nstream\n").encode() + data + b"\nendstream"
    parts = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << {page} >> >>".encode(),
             f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream", extra]
    out, places = b"%PDF-1.4\n", []
    for i, part in enumerate(parts, 1):
        places.append(len(out))
        out += f"{i} 0 obj\n".encode() + part + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(parts) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{p:010d} 00000 n \n".encode() for p in places)
    path.write_bytes(out + f"trailer << /Size {len(parts) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF".encode())
    return path


def picture_of(lines, tmp_path):
    """What a scanner would make of a page."""
    import pypdfium2
    document = pypdfium2.PdfDocument(make_pdf(tmp_path / "source.pdf", lines))
    picture = document[0].render(scale=200 / 72, grayscale=True).to_numpy().copy()
    document.close()
    return picture[:, :, 0] if picture.ndim == 3 else picture


@pytest.fixture
def door(db, intake):
    return TextIntake(db, intake, lambda: ist(2026, 8, 1))


def test_a_pdf_with_its_address_beside_it(door, tmp_path):
    folder = tmp_path / "typed"
    folder.mkdir()
    make_pdf(folder / "results.pdf")
    (folder / "results.pdf.about").write_text(
        "url: https://nseindia.com/results.pdf\npublished: 2026-07-30 17:30\ntitle: Results\n", encoding="utf-8")
    counts, _ = door.add_folder(tmp_path)
    assert counts["typed"]["new"] == 1 and counts["typed"]["refused"] == 0     # the .about file is not a text
    row, = door.db.query("SELECT * FROM raw_document")
    assert (row["source_id"], row["title"]) == ("nseindia.com", "Results")
    assert "for the quarter ended 30 June 2026. Revenue grew 10%" in row["body"]    # the line break is healed


def test_a_pdf_from_the_command_line_has_an_address_too(door, tmp_path):
    door.add_file(make_pdf(tmp_path / "a.pdf"), "typed", url="https://bseindia.com/a", published="2026-07-30 17:30")
    assert door.db.query("SELECT source_id FROM raw_document") == [{"source_id": "bseindia.com"}]


@pytest.mark.skipif(not shutil.which("tesseract"), reason="Tesseract is not installed")
def test_a_scan_is_read_and_marked(door, tmp_path, intake):
    from sutra.clean.run import clean, documents
    door.add_file(make_pdf(tmp_path / "scan.pdf", picture=picture_of(LINES, tmp_path)), "typed")
    assert "Revenue grew 10%" in door.db.query("SELECT body FROM raw_document")[0]["body"]
    version, _ = clean(door.db, intake, ist(2026, 8, 1))
    assert "scanned" in documents(door.db, version, ist(2026, 8, 1))[0]["quality_flags"]


def test_a_scan_without_tesseract_is_refused_with_the_reason(door, tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    count = door.add_file(make_pdf(tmp_path / "scan.pdf", picture=picture_of(LINES, tmp_path)), "typed")
    assert count["refused"] == 1
    assert "Tesseract" in door.db.query("SELECT reason FROM quarantine")[0]["reason"]


@pytest.mark.parametrize("content, words", [(b"not a pdf at all", "cannot be opened"), (b"", "cannot be opened")])
def test_a_broken_file_is_refused(door, tmp_path, content, words):
    (tmp_path / "bad.pdf").write_bytes(content)
    assert door.add_file(tmp_path / "bad.pdf", "typed")["refused"] == 1
    assert words in door.db.query("SELECT reason FROM quarantine")[0]["reason"]


def test_an_empty_page_holds_no_text(door, tmp_path):
    assert door.add_file(make_pdf(tmp_path / "empty.pdf", [""]), "typed")["refused"] == 1


def test_a_report_of_several_pages_keeps_its_page_numbers(tmp_path):
    """Two one-page files joined into one. A card must say on which page a figure stands."""
    import pypdfium2

    from sutra.connectors.pdf import read_pdf
    both = pypdfium2.PdfDocument.new()
    for i, words in enumerate((["The first page says little."], ["Steel is 11% of total cost."])):
        page = pypdfium2.PdfDocument(make_pdf(tmp_path / f"{i}.pdf", words))
        both.import_pages(page)
        page.close()
    both.save(str(tmp_path / "both.pdf"))
    both.close()
    text, scanned, cut = read_pdf(tmp_path / "both.pdf")
    assert text == "[page 1]\nThe first page says little.\n\n[page 2]\nSteel is 11% of total cost." and not (scanned or cut)
    assert "[page" not in read_pdf(tmp_path / "0.pdf")[0]              # one page needs no number


def test_lines_of_a_table_stay_apart():
    table = "Revenue 2,100\nProfit 150\n\nNotes"
    assert tidy_lines(table) == table

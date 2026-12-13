"""Chapter detection for Grade 10 Computer Science and Economics PDFs."""

from __future__ import annotations

from app.services.curriculum import curriculum_grade10_dir
from app.services.pdf_text import (
    _parse_computer_unit_toc,
    _parse_preeti_unit_single_page_toc,
    detect_chapters,
    extract_pdf_pages,
)


def test_computer_unit_toc_parser():
    raw = """Contents
Unit 1
Computer Network and Communication
1
Unit 2
Database Management System
37
Unit 3
Multimedia
81
Unit 4
Programming in Python
141
Unit 5
AI and Contemporary Technologies
229
"""
    chapters = _parse_computer_unit_toc(raw)
    assert [c["title"] for c in chapters] == [
        "Computer Network and Communication",
        "Database Management System",
        "Multimedia",
        "Programming in Python",
        "AI and Contemporary Technologies",
    ]
    assert chapters[0]["page_start"] == 1
    assert chapters[4]["page_start"] == 229


def test_economics_unit_toc_parser():
    raw = """ljifoj:t'
PsfO !
cy{zf:qsf] cfwf/e"t cjwf/0ff / ;fwgsf] afF8kmfF6
!
PsfO @
Joli6 cy{zf:q
@!
PsfO #
;dli6 cy{zf:q
&^
PsfO $
ljsf; cy{zf:q
!)!
PsfO %
g]kfnsf] cy{tGq
!!$
PsfO ^
cy{zf:qdf kl/df0ffTds k4lt
!$*
"""
    chapters = _parse_preeti_unit_single_page_toc(raw)
    assert len(chapters) == 6
    assert chapters[0]["page_start"] == 1
    assert chapters[3]["page_start"] == 101


def test_computer_science_toc_units():
    pdf = curriculum_grade10_dir() / "NEB_G10_Computer_Science_2082.pdf"
    if not pdf.exists():
        return
    pages = extract_pdf_pages(pdf)
    chapters = detect_chapters(pages, file_path=pdf)
    titles = [c["title"].lower() for c in chapters]
    assert len(chapters) >= 5
    assert any("network" in t for t in titles)
    assert any("python" in t or "database" in t for t in titles)
    assert chapters[0]["page_start"] == 1


def test_science_toc_not_confused_with_unit_chapter():
    """Science TOC is ljifo;\"rL — do not pick the later 'types of units' body page."""
    pdf = curriculum_grade10_dir() / "NEB_G10_Science_Technology_2082.pdf"
    if not pdf.exists():
        return
    pages = extract_pdf_pages(pdf)
    chapters = detect_chapters(pages, file_path=pdf)
    assert len(chapters) == 19
    assert chapters[0]["page_start"] == 1
    assert chapters[1]["page_start"] == 15
    assert chapters[-1]["page_start"] >= 400


def test_economics_toc_units():
    pdf = curriculum_grade10_dir() / "NEB_G10_Economics_2082.pdf"
    if not pdf.exists():
        return
    pages = extract_pdf_pages(pdf)
    chapters = detect_chapters(pages, file_path=pdf)
    assert len(chapters) >= 6
    assert chapters[0]["page_start"] == 1
    # Later units should advance through the book
    assert chapters[-1]["page_start"] > 100
"""Robust CDC textbook PDF extraction: Preeti→Unicode + TOC chapter detection."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# Preeti / Kantipur digit glyphs often used for TOC page numbers
_PREETI_DIGIT = str.maketrans("!@#$%^&*()", "1234567890")

_TOC_MARKERS_RAW = (
    'ljifo;"rL',
    "ljifo;\"rL",
    "ljifoj:t'",  # Preeti विषयवस्तु — Economics contents listing
    "Table of Contents",
    "Contents",
    "विषयसूची",
)
_TOC_MARKERS_UNI = ("विषयसूची", "table of contents", "contents")

_CHAPTER_PATTERNS = [
    re.compile(r"(?im)^\s*chapter\s+(\d+)[:.\s\-]+(.+)$"),
    re.compile(r"(?im)^\s*unit\s+(\d+)[:.\s\-]+(.+)$"),
    re.compile(r"(?im)^\s*lesson\s+(\d+)[:.\s\-]+(.+)$"),
    re.compile(r"(?im)^\s*अध्याय\s+([\d०-९]+)[:.\s\-]+(.+)$"),
    re.compile(r"(?im)^\s*एकाइ\s+([\d०-९]+)[:.\s\-]+(.+)$"),
    re.compile(r"(?im)^\s*पाठ\s+([\d०-९]+)[:.\s\-]+(.+)$"),
]

_DEV_DIGIT = str.maketrans("०१२३४५६७८९", "0123456789")

_LATIN_LETTER = re.compile(r"[A-Za-z]")
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def _looks_like_preeti(text: str) -> bool:
    if not text or not text.strip():
        return False
    sample = text[:4000]
    latin = len(_LATIN_LETTER.findall(sample))
    dev = len(_DEVANAGARI.findall(sample))
    if latin < 20:
        return False
    # CDC Preeti dumps are dense Latin with few/no Devanagari
    markers = ("|" in sample or "]" in sample or "\\" in sample or "sf]" in sample or "M " in sample)
    return latin > max(dev * 3, 25) and markers


def _preeti_to_unicode(text: str) -> str:
    try:
        from nepali_converter import convert

        return convert(text, "preeti")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Preeti conversion failed: %s", exc)
        return text


def _normalize_digits(token: str) -> str | None:
    token = token.strip().translate(_PREETI_DIGIT).translate(_DEV_DIGIT)
    token = re.sub(r"[^\d]", "", token)
    return token if token.isdigit() else None


def _english_parenthetical(raw_title: str) -> str | None:
    matches = re.findall(r"\(([A-Za-z][^)]{1,80})\)", raw_title)
    for m in matches:
        cleaned = re.sub(r"\s+", " ", m).strip()
        if len(cleaned) >= 3 and _LATIN_LETTER.search(cleaned):
            return cleaned[:200]
    return None


def extract_pdf_pages(file_path: Path) -> list[tuple[int, str]]:
    """Return (1-based page, Unicode text). Prefers PyMuPDF; falls back to pypdf."""
    pages: list[tuple[int, str]] = []
    try:
        import pymupdf

        doc = pymupdf.open(file_path)
        try:
            for i in range(len(doc)):
                raw = doc[i].get_text() or ""
                text = _preeti_to_unicode(raw) if _looks_like_preeti(raw) else raw
                # Clean common conversion artifacts
                text = text.replace("\x03", "").replace("\u202f", " ")
                pages.append((i + 1, text.strip()))
        finally:
            doc.close()
        return pages
    except Exception as exc:  # noqa: BLE001
        logger.warning("PyMuPDF extract failed (%s); falling back to pypdf", exc)

    from pypdf import PdfReader

    reader = PdfReader(str(file_path))
    for i, page in enumerate(reader.pages):
        raw = page.extract_text() or ""
        text = _preeti_to_unicode(raw) if _looks_like_preeti(raw) else raw
        pages.append((i + 1, text.strip()))
    return pages


def _raw_pages(file_path: Path) -> list[tuple[int, str]]:
    try:
        import pymupdf

        doc = pymupdf.open(file_path)
        try:
            return [(i + 1, doc[i].get_text() or "") for i in range(len(doc))]
        finally:
            doc.close()
    except Exception:
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        return [(i + 1, page.extract_text() or "") for i, page in enumerate(reader.pages)]


def _find_toc_page(raw_pages: list[tuple[int, str]]) -> tuple[int, str] | None:
    best: tuple[int, str] | None = None
    best_score = 0
    for page_num, raw in raw_pages[:25]:
        score = 0
        head = raw.lstrip()[:120]
        has_contents_heading = False
        if "Table of Contents" in raw or "table of contents" in raw.lower():
            score += 20
            has_contents_heading = True
        if re.search(r"(?m)^\s*Contents\s*$", raw):
            score += 20
            has_contents_heading = True
        if any(m in raw for m in _TOC_MARKERS_RAW if m not in {"Contents", "Table of Contents"}):
            score += 20
            has_contents_heading = True
        # Economics contents page starts with Preeti विषयवस्तु — not a mid-preface mention
        if head.startswith("ljifoj:t"):
            score += 20
            has_contents_heading = True
        # Preeti "एकाइ" (PsfO) is on Economics TOC *and* Science body pages about units.
        # Only boost it when this page is already a contents listing.
        if raw.count("PsfO") >= 3:
            score += 8 if has_contents_heading else 1
        if re.search(r"(?m)^\s*Unit\s+\d", raw) and re.search(r"(?m)^\s*Contents\s*$", raw):
            score += 6
        uni = _preeti_to_unicode(raw) if _looks_like_preeti(raw) else raw
        if "विषयसूची" in uni[:200]:
            score += 20
            has_contents_heading = True
        if score > best_score:
            best_score = score
            best = (page_num, raw)
    if best is not None and best_score >= 6:
        return best
    return None


_EN_TOC_SKIP = {
    "Reading",
    "Speaking",
    "Listening",
    "Grammar",
    "Writing",
    "Project",
    "Work",
    "Page",
    "Unit",
    "Title",
    "Table of Contents",
    "English 10",
}


def _is_english_unit_header(lines: list[str], idx: int) -> bool:
    if idx >= len(lines) or not re.fullmatch(r"\d{1,2}", lines[idx]):
        return False
    num = int(lines[idx])
    if not 1 <= num <= 20:
        return False
    if idx + 1 >= len(lines):
        return False
    nxt = lines[idx + 1]
    if not nxt or nxt in _EN_TOC_SKIP or re.fullmatch(r"\d{1,3}", nxt):
        return False
    if not nxt[0].isalpha():
        return False
    # Unit titles are short; long lines are usually reading passage titles
    return len(nxt.split()) <= 5


def _parse_computer_unit_toc(raw: str) -> list[dict[str, Any]]:
    """CDC Computer Science: 'Unit 1\\nComputer Network…\\n1'."""
    pattern = re.compile(
        r"(?mi)^\s*Unit\s+(\d{1,2})\s*\n([A-Za-z][^\n]{2,90}?)\s*\n\s*(\d{1,3})\s*$"
    )
    entries: list[dict[str, Any]] = []
    for match in pattern.finditer(raw):
        title = re.sub(r"\s+", " ", match.group(2)).strip(" .\t")
        if len(title) < 3:
            continue
        entries.append(
            {
                "number": int(match.group(1)),
                "title": title[:200],
                "page_start": int(match.group(3)),
            }
        )
    if len(entries) < 3:
        return []
    return _finalize_page_ends(entries)


def _parse_preeti_unit_single_page_toc(raw: str) -> list[dict[str, Any]]:
    """Economics-style units: 'PsfO !\\ntitle\\n!' (one printed start page, no range)."""
    if raw.count("PsfO") < 3:
        return []
    pattern = re.compile(
        r"(?ms)^PsfO[^\n]*\n([^\n]{3,140}?)\n\s*([!@#$%^&*()0-9१-९]{1,3})\s*$"
    )
    entries: list[dict[str, Any]] = []
    for match in pattern.finditer(raw):
        raw_title = match.group(1).strip()
        if raw_title.startswith("kf7") or "ljifoj:t" in raw_title:
            continue
        page = _normalize_digits(match.group(2))
        if not page:
            continue
        uni = _preeti_to_unicode(raw_title)
        title = _english_parenthetical(raw_title) or uni
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 2:
            continue
        entries.append(
            {
                "number": len(entries) + 1,
                "title": title[:200],
                "page_start": int(page),
            }
        )
    if len(entries) < 3:
        return []
    return _finalize_page_ends(entries)


def _parse_english_unit_toc(raw: str, *, min_entries: int = 1) -> list[dict[str, Any]]:
    """Parse multi-column English Grade 10 TOC (unit number … page)."""
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    while lines and (lines[0] in _EN_TOC_SKIP or re.fullmatch(r"\d{1,3}", lines[0])):
        if _is_english_unit_header(lines, 0):
            break
        lines.pop(0)

    headers = [i for i in range(len(lines)) if _is_english_unit_header(lines, i)]
    entries: list[dict[str, Any]] = []
    for h_i, start in enumerate(headers):
        num = int(lines[start])
        stop = headers[h_i + 1] if h_i + 1 < len(headers) else len(lines)
        title_parts: list[str] = []
        for j in range(start + 1, stop):
            if re.fullmatch(r"\d{1,3}", lines[j]) or lines[j] in _EN_TOC_SKIP:
                break
            if title_parts and (len(lines[j].split()) >= 6 or lines[j].startswith("Poem:")):
                break
            title_parts.append(lines[j])
            if len(title_parts) >= 2:
                break
        page = None
        for t in range(stop - 1, start, -1):
            if re.fullmatch(r"\d{1,3}", lines[t]):
                page = int(lines[t])
                break
        title = re.sub(r"\s+", " ", " ".join(title_parts)).strip(" ,")
        prev_page = entries[-1]["page_start"] if entries else 0
        if title and page is not None and len(title) >= 3 and page >= prev_page:
            entries.append({"number": num, "title": title[:200], "page_start": page})
    if len(entries) < min_entries:
        return []
    return _finalize_page_ends(entries)


def _parse_social_toc(raw: str) -> list[dict[str, Any]]:
    """Prefer Social Studies *units* (cleaner English mapping) over every lesson."""
    # Unit rows may be:
    #   PsfO Ps\n title \n!—@)
    #   PsfO cf7 \t title \t\n@!$—@%$
    unit = re.compile(
        r"(?ms)PsfO[^\n]*?(?:\n|\t)+\s*([^\n\t]{3,100}?)\s*(?:\n|\t)+"
        r"([!@#$%^&*()0-9१-९]{1,3})\s*[—\-–]\s*([!@#$%^&*()0-9१-९]{1,3})"
    )
    entries: list[dict[str, Any]] = []
    for match in unit.finditer(raw):
        start = _normalize_digits(match.group(2))
        end = _normalize_digits(match.group(3))
        if not start or not end:
            continue
        raw_title = match.group(1).strip()
        if "ljifoj:t" in raw_title or raw_title.startswith("kf7"):
            continue
        uni_title = _preeti_to_unicode(raw_title)
        if "विषयवस्तु" in uni_title:
            continue
        title = _english_parenthetical(raw_title) or uni_title
        title = re.sub(r"\s+", " ", title).strip()
        if len(title) < 2:
            continue
        entries.append(
            {
                "number": len(entries) + 1,
                "title": title[:200],
                "page_start": int(start),
                "page_end": int(end),
            }
        )
    if len(entries) >= 3:
        return _finalize_page_ends(entries)

    # Fallback: individual पाठ lessons
    social = re.compile(
        r"(?ms)(?:kf7|पाठ)\s*([!@#$%^&*()0-9१-९]{1,2})\s*\n?([^\n]{3,80}?)\s*\n\s*"
        r"([!@#$%^&*()0-9१-९]{1,3})(?:\s|\n|$)"
    )
    entries = []
    for match in social.finditer(raw):
        num = _normalize_digits(match.group(1))
        page = _normalize_digits(match.group(3))
        if not num or not page:
            continue
        raw_title = match.group(2).strip()
        if raw_title.startswith("PsfO"):
            continue
        title = _english_parenthetical(raw_title) or _preeti_to_unicode(raw_title)
        title = re.sub(r"\s+", " ", title).strip()
        if title.startswith("एकाइ") or len(title) < 2:
            continue
        entries.append({"number": int(num), "title": title[:200], "page_start": int(page)})
    if not entries:
        return []
    for i, item in enumerate(entries, start=1):
        item["number"] = i
    return _finalize_page_ends(entries)


def _parse_toc_entries_from_raw(raw: str) -> list[dict[str, Any]]:
    """Parse CDC-style TOC lines from Preeti or English raw text."""
    entries: list[dict[str, Any]] = []

    cs_units = _parse_computer_unit_toc(raw)
    if cs_units:
        return cs_units

    econ_units = _parse_preeti_unit_single_page_toc(raw)
    if econ_units:
        return econ_units

    # Social Studies uses many "kf7 N" lesson rows — handle before generic patterns.
    if raw.count("kf7") >= 5 or raw.count("पाठ") >= 5:
        social = _parse_social_toc(raw)
        if len(social) >= 5:
            return social

    # English Opt Math / English books: "1. Function 1 – 13" or "1\tFunction\t1 – 13"
    en_line = re.compile(
        r"(?m)^\s*(\d{1,2})[.)\t ]+\s*([A-Za-z][^\n]{2,80}?)\s+(\d{1,3})\s*[–\-—]\s*(\d{1,3})\s*$"
    )
    for match in en_line.finditer(raw):
        entries.append(
            {
                "number": int(match.group(1)),
                "title": re.sub(r"\s+", " ", match.group(2)).strip(" .-"),
                "page_start": int(match.group(3)),
                "page_end": int(match.group(4)),
            }
        )
    if entries:
        return _dedupe_chapters(entries)

    if "Table of Contents" in raw or "English 10" in raw or re.search(r"(?m)^\s*Unit\s+\d", raw):
        en_units = _parse_english_unit_toc(raw)
        if en_units:
            return en_units

    # Math-style Preeti TOC with English parentheses and Preeti page ranges
    math_block = re.compile(
        r"(?ms)([!@#$%^&*()]{1,2}|\d{1,2})\s*\n([^\n]{3,120}?)\n"
        r"([!@#$%^&*()0-9]{1,3})\s*[–\-—]\s*([!@#$%^&*()0-9]{1,3})"
    )
    for match in math_block.finditer(raw):
        num = _normalize_digits(match.group(1))
        start = _normalize_digits(match.group(3))
        end = _normalize_digits(match.group(4))
        if not (num and start and end):
            continue
        raw_title = match.group(2).strip()
        title = _english_parenthetical(raw_title)
        if not title:
            title = _preeti_to_unicode(raw_title)
            title = re.sub(r"\s+", " ", title).strip()
            title = re.sub(r"٩.*?٠", "", title).strip()
        if len(title) < 2:
            continue
        entries.append(
            {
                "number": int(num),
                "title": title[:200],
                "page_start": int(start),
                "page_end": int(end),
            }
        )
    if len(entries) >= 5:
        return _dedupe_chapters(entries)
    entries = []

    # Accounting-style: "!\t\ntitle \t\n21" (no equals, ASCII page)
    acct = re.compile(
        r"(?ms)^([!@#$%^&*()]{1,2}|\d{1,2})\s*\n([^\n]{3,120}?)\s*\n\s*(\d{1,3})\s*$"
    )
    for match in acct.finditer(raw):
        num = _normalize_digits(match.group(1))
        page = match.group(3)
        if not num or not page.isdigit():
            continue
        raw_title = match.group(2).strip()
        if raw_title.lower() in {"title", "page", "unit"}:
            continue
        title = _english_parenthetical(raw_title) or _preeti_to_unicode(raw_title)
        title = re.sub(r"\s+", " ", title).replace("\x03", "").strip()
        if len(title) < 2:
            continue
        entries.append({"number": int(num), "title": title[:200], "page_start": int(page)})
    if len(entries) >= 5:
        return _finalize_page_ends(entries)
    entries = []

    # Science / Nepali-style: "!= \t\ntitle \t\n[genre \t\n]page"
    sci = re.compile(
        r"(?ms)([!@#$%^&*()]{1,2}|\d{1,2})=\s*\n([^\n=]{3,120}?)\s*\n"
        r"(?:([^\n]{2,40}?)\s*\n)?\s*([!@#$%^&*()0-9]{1,3})\s*(?:\n|$)"
    )
    for match in sci.finditer(raw):
        num = _normalize_digits(match.group(1))
        page = _normalize_digits(match.group(4))
        if not num or not page:
            continue
        raw_title = match.group(2).strip()
        title = _english_parenthetical(raw_title) or _preeti_to_unicode(raw_title)
        title = re.sub(r"\s+", " ", title).strip(" .\t")
        if len(title) < 2:
            continue
        if "कक्षा" in title and len(title) < 40:
            continue
        entries.append({"number": int(num), "title": title[:200], "page_start": int(page)})
    if entries:
        return _dedupe_chapters(entries)

    social = _parse_social_toc(raw)
    if social:
        return social

    en_units = _parse_english_unit_toc(raw)
    if en_units:
        return en_units

    return []


def _dedupe_chapters(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_num: dict[int, dict[str, Any]] = {}
    for item in entries:
        by_num.setdefault(item["number"], item)
    ordered = [by_num[k] for k in sorted(by_num)]
    return _finalize_page_ends(ordered)


def _finalize_page_ends(entries: list[dict[str, Any]], last_page: int | None = None) -> list[dict[str, Any]]:
    ordered = sorted(entries, key=lambda e: (e["page_start"], e["number"]))
    for i, item in enumerate(ordered):
        if i + 1 < len(ordered):
            item["page_end"] = max(item["page_start"], ordered[i + 1]["page_start"] - 1)
        else:
            item["page_end"] = last_page or item.get("page_end") or item["page_start"]
    return ordered


def detect_chapters_from_headings(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for page_num, text in pages:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for i, stripped in enumerate(lines):
            matched = False
            for pattern in _CHAPTER_PATTERNS:
                match = pattern.match(stripped)
                if not match:
                    continue
                num_raw = str(match.group(1)).translate(_DEV_DIGIT)
                if not num_raw.isdigit():
                    continue
                title = match.group(2).strip()[:200]
                found.append(
                    {
                        "number": int(num_raw),
                        "title": title,
                        "page_start": page_num,
                    }
                )
                matched = True
                break
            if matched:
                continue
            # Computer Science body: "Unit 1" then title on the next line(s)
            um = re.fullmatch(r"(?i)unit\s+(\d{1,2})", stripped)
            if um and i + 1 < len(lines):
                nxt = lines[i + 1]
                if nxt and not re.fullmatch(r"\d{1,3}", nxt) and not re.fullmatch(r"(?i)unit\s+\d+", nxt):
                    extra = lines[i + 2] if i + 2 < len(lines) else ""
                    title = nxt
                    if extra and extra[0].isalpha() and len(extra.split()) <= 4:
                        title = f"{nxt} {extra}"
                    found.append(
                        {
                            "number": int(um.group(1)),
                            "title": title[:200],
                            "page_start": page_num,
                        }
                    )
    return _dedupe_chapters(found) if found else []


def _looks_like_toc_page(text: str) -> bool:
    """True for contents listings (many page ranges), not chapter body pages."""
    if not text:
        return False
    lower = text.lower()
    if "विषयसूची" in text or "table of contents" in lower or "ljifo;\"rL" in text or "ljifo;\"rL" in lower:
        return True
    # Preeti TOC marker / many range rows
    if text.count("k[i7") >= 1 and text.count("–") + text.count("—") >= 3:
        return True
    ranges = len(re.findall(r"\d{1,3}\s*[–\-—]\s*\d{1,3}", text))
    ranges += len(re.findall(r"[!@#$%^&*()]{1,3}\s*[–\-—]\s*[!@#$%^&*()]{1,3}", text))
    return ranges >= 4


# Bundled CDC PDFs: cover/preface/TOC before printed page 1 (verified against files)
_KNOWN_PDF_OFFSETS = {
    "NEB_G10_Mathematics_2081.pdf": 6,
    "NEB_G10_Science_Technology_2082.pdf": 4,
    "NEB_G10_Nepali_2082.pdf": 4,
    "NEB_G10_Social_Studies_2082.pdf": 8,
    "NEB_G10_Office_Operations_Accounting_2082.pdf": 4,
    "NEB_G10_Optional_Mathematics_English.pdf": 4,
    "NEB_G10_English_2082.pdf": 8,
    "NEB_G10_Computer_Science_2082.pdf": 7,
    "NEB_G10_Economics_2082.pdf": 4,
}


def detect_pdf_page_offset(
    pages: list[tuple[int, str]],
    toc_entries: list[dict[str, Any]],
    file_path: Path | None = None,
) -> int:
    """Map TOC printed page numbers → PDF page indices.

    CDC books often have cover/preface/TOC before printed page 1, so PDF page N
    is not the same as the page number printed in the textbook / listed in TOC.
    """
    if not toc_entries or not pages:
        return 0
    first = toc_entries[0]
    printed_start = int(first.get("page_start") or 1)
    title = (first.get("title") or "").strip()
    needles: list[str] = []
    eng = re.search(r"\(([^)]{3,80})\)", title)
    if eng:
        needles.append(eng.group(1).strip())
    base = re.sub(r"\s*\([^)]*\)\s*", " ", title).strip()
    if len(base) >= 3:
        needles.append(base)
    # Common first-unit English markers when TOC title is still Preeti-heavy
    for token in re.findall(r"[A-Za-z][A-Za-z \-]{2,40}", title):
        if token.lower() not in {"the", "and", "for", "with"}:
            needles.append(token)
    # De-dupe while preserving order
    seen_n: set[str] = set()
    uniq_needles: list[str] = []
    for n in needles:
        key = n.lower()
        if key in seen_n or len(n) < 3:
            continue
        seen_n.add(key)
        uniq_needles.append(n)

    # Skip cover + TOC pages; search for first chapter body heading
    for pdf_page, text in pages:
        if pdf_page < 3:
            continue
        hay = text or ""
        if _looks_like_toc_page(hay):
            continue
        hay_l = hay.lower()
        # Prefer a heading-like hit near the start of the page
        head = hay[:240]
        head_l = head.lower()
        matched = None
        for n in uniq_needles:
            if n in head or n.lower() in head_l or n in hay or n.lower() in hay_l:
                matched = n
                break
        if not matched:
            continue
        # Confirm this looks like chapter body (printed page numeral and/or title in header)
        head_lines = [ln.strip() for ln in hay.splitlines()[:12] if ln.strip()]
        header = " ".join(head_lines[:8])
        printed_token = str(printed_start)
        printed_dev = printed_token.translate(str.maketrans("0123456789", "०१२३४५६७८९"))
        has_printed_num = bool(
            printed_token in head_lines
            or printed_dev in head_lines
            or re.search(rf"(?<!\d){re.escape(printed_token)}(?!\d)", header)
            or re.search(rf"(?<!\d){re.escape(printed_dev)}(?!\d)", header)
        )
        title_in_header = matched.lower() in header.lower() or matched in header
        # Strong English unit titles (Sets, Function, …) are enough once TOC pages are skipped
        strong_english = matched.isascii() and len(matched) >= 4 and title_in_header
        if not (has_printed_num or strong_english or title_in_header):
            continue
        offset = pdf_page - printed_start
        if 0 <= offset <= 40:
            logger.info(
                "Detected PDF page offset %s (PDF p.%s ≈ printed p.%s for '%s')",
                offset,
                pdf_page,
                printed_start,
                title[:60],
            )
            return offset

    if file_path is not None:
        known = _KNOWN_PDF_OFFSETS.get(file_path.name)
        if known:
            logger.info("Using known PDF page offset %s for %s", known, file_path.name)
            return known
    return 0


def detect_chapters(pages: list[tuple[int, str]], file_path: Path | None = None) -> list[dict[str, Any]]:
    """Detect chapters via TOC first, then heading heuristics.

    Chapter ``page_start`` / ``page_end`` are **printed** textbook page numbers
    (what students see). Use :func:`detect_pdf_page_offset` when aligning PDF
    extraction indices to those printed pages.
    """
    toc_entries: list[dict[str, Any]] = []
    if file_path is not None and file_path.exists():
        raw_pages = _raw_pages(file_path)
        toc = _find_toc_page(raw_pages)
        if toc:
            toc_page = toc[0]
            toc_entries = _parse_computer_unit_toc(toc[1]) or _parse_preeti_unit_single_page_toc(toc[1])
            # Social Studies: concatenate TOC pages so all units are visible at once
            if not toc_entries and (toc[1].count("PsfO") >= 3 or toc[1].count("kf7") >= 5):
                social_blob = "\n".join(
                    raw for page_num, raw in raw_pages if toc_page <= page_num <= toc_page + 4
                )
                social_units = _parse_social_toc(social_blob)
                if len(social_units) >= 3:
                    toc_entries = social_units

            # Parse the primary TOC page first (Science/Math/Nepali/Accounting)
            if not toc_entries:
                toc_entries = _parse_toc_entries_from_raw(toc[1])
            # Multi-page TOCs (English / Social): merge subsequent pages without
            # concatenating (avoids PDF running headers becoming fake page numbers)
            if len(toc_entries) < 8 or "English 10" in toc[1] or (
                toc[1].count("kf7") >= 3 and len(toc_entries) > 15
            ):
                merged: list[dict[str, Any]] = list(toc_entries)
                seen = {(e.get("title"), e["page_start"]) for e in merged}
                for page_num, raw2 in raw_pages:
                    if not (toc_page < page_num <= toc_page + 4):
                        continue
                    more = _parse_toc_entries_from_raw(raw2)
                    if not more and "English 10" in raw2:
                        more = _parse_english_unit_toc(raw2, min_entries=1)
                    for e in more:
                        key = (e.get("title"), e["page_start"])
                        if key in seen:
                            continue
                        seen.add(key)
                        merged.append(e)
                if len(merged) > len(toc_entries):
                    toc_entries = merged
            cleaned: list[dict[str, Any]] = []
            for e in toc_entries:
                title = (e.get("title") or "").strip()
                if title.startswith("एकाइ") or re.fullmatch(r"(?i)unit\s+\d{1,2}", title):
                    continue
                if "कक्षा" in title and ":" in title:
                    continue
                cleaned.append(e)
            toc_entries = cleaned
            if toc_entries:
                toc_entries = sorted(toc_entries, key=lambda e: (e["page_start"], e.get("number", 0)))
                nums = [e["number"] for e in toc_entries]
                if len(nums) != len(set(nums)):
                    for i, e in enumerate(toc_entries, start=1):
                        e["number"] = i
                else:
                    # Keep author numbering but ensure sorted order uses number as secondary
                    for i, e in enumerate(toc_entries, start=1):
                        e["number"] = i
                # Keep printed page ends from TOC ranges (not PDF page count)
                toc_entries = _finalize_page_ends(toc_entries, last_page=None)
                # If last chapter has no end, use last printed start + remaining estimate
                if toc_entries and not toc_entries[-1].get("page_end"):
                    toc_entries[-1]["page_end"] = toc_entries[-1]["page_start"]
                logger.info("TOC chapters for %s: %s", file_path.name, len(toc_entries))
                return toc_entries

    heading = detect_chapters_from_headings(pages)
    if heading:
        last_page = pages[-1][0] if pages else heading[-1]["page_start"]
        heading[-1]["page_end"] = last_page
        return heading
    return []


def page_ref_label(page_start: int | None, page_end: int | None) -> str | None:
    if not page_start:
        return None
    if page_end and page_end != page_start:
        return f"pp.{page_start}-{page_end}"
    return f"p.{page_start}"

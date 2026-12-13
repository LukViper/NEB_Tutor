"""Official English chapter titles for CDC Grade 10 books imported from Nepali PDFs.

English edition scans often have no extractable text, so we keep Nepali PDF content
but display CDC English unit/chapter names in the app.
"""

from __future__ import annotations

import re

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")

# CDC Science & Technology Grade 10 (English translation TOC)
SCI_EN: dict[int, str] = {
    1: "Scientific Learning",
    2: "Classification of Living Beings",
    3: "Honey Bee",
    4: "Heredity",
    5: "Physiological Structure and Life Process",
    6: "Nature and Environment",
    7: "Motion and Force",
    8: "Pressure",
    9: "Heat",
    10: "Wave",
    11: "Electricity and Magnetism",
    12: "Universe",
    13: "Information and Communication Technology",
    14: "Classification of Elements",
    15: "Chemical Reaction",
    16: "Gases",
    17: "Metals and Non-metals",
    18: "Hydrocarbon and its Compounds",
    19: "Chemicals used in Daily Life",
}

# Office Operations and Accounting Grade 10
ACCOUNT_EN: dict[int, str] = {
    1: "Office Management and Procedure",
    2: "Filing and Indexing",
    3: "Bank, Insurance and Financial Institutions",
    4: "Introduction to Tax",
    5: "Business Accounting",
    6: "Bank Reconciliation",
    7: "Accounting Errors",
    8: "Final Accounts",
    9: "Government Accounting System of Nepal",
    10: "Revenue Accounting",
    11: "Accounting of Government Expenditure",
    12: "Store Accounting",
    13: "Fund Accounting and Deposit Accounting",
    14: "Internal Control and Audit",
    15: "Agencies in Nepal's Government Accounting System",
    16: "Use of ICT in Office Operation and Accounting",
}

# Social Studies Grade 10 — unit-level English titles (CDC structure)
SOC_UNIT_EN: dict[int, str] = {
    1: "We and Our Society",
    2: "Development and Infrastructure",
    3: "Our Social Values and Norms",
    4: "Social Problems and Solutions",
    5: "Civic Awareness",
    6: "Our Earth",
    7: "Our Past",
    8: "Economic Activities",
    9: "Our International Relations and Cooperation",
    10: "Population and its Management",
}

# Optional: common Social lesson English glosses by Nepali title (best-effort)
SOC_LESSON_EN: dict[str, str] = {
    "सामाजिकीकरण": "Socialization",
    "हाम्रा पहिचान": "Our Identities",
    "विविधतामा एकता": "Unity in Diversity",
    "हाम्रा राष्ट्रिय गौरव": "Our National Pride",
    "मानव विकास सूचकाङ्क": "Human Development Index",
    "दिगो विकास": "Sustainable Development",
    "नेपालमा सङ्घीयता": "Federalism in Nepal",
    "राष्ट्रिय गौरवका आयोजनाहरू": "Projects of National Pride",
    "हाम्रा राष्ट्रिय सम्पदा": "Our National Heritage",
    "हाम्रा लोकगीत": "Our Folk Songs",
    "नेपाली लोकबाजा": "Nepali Folk Instruments",
    "हाम्रा लोक तथा शास्त्रीय नृत्य": "Our Folk and Classical Dances",
    "हाम्रा राष्ट्रिय दिवसहरू": "Our National Days",
    "अन्तर्राष्ट्रिय व्यक्तित्वहरू": "International Personalities",
    "विश्वबन्धुत्व र मानवता": "International Brotherhood and Humanity",
    "हाम्रो सामाजिक दायित्व": "Our Social Responsibility",
    "हाम्रो पृथ्वी": "Our Earth",
    "वित्तीय शिक्षा": "Financial Literacy",
    "वित्तीय उपकरण": "Financial Instruments",
    "सहकारी": "Cooperatives",
    "बचत र बिमा": "Saving and Insurance",
    "राजस्व": "Revenue",
    "आवधिक योजना": "Periodic Plans",
    "नेपालको परराष्ट्र नीति": "Nepal's Foreign Policy",
    "संयुक्त राष्ट्रसङ्घ": "United Nations",
    "विश्वव्यापीकरण र स्थानीयकरण": "Globalization and Localization",
    "सूचना तथा सञ्चार प्रविधि": "Information and Communication Technology",
    "समसामयिक घटना": "Current Affairs",
    "सामुदायिक स्वास्थ्य": "Community Health",
}

# CDC Computer Science Grade 10 (English textbook TOC)
COMP_EN: dict[int, str] = {
    1: "Computer Network and Communication",
    2: "Database Management System",
    3: "Multimedia",
    4: "Programming in Python",
    5: "AI and Contemporary Technologies",
}

# CDC Economics Grade 10 (English unit names from the Nepali edition)
ECON_EN: dict[int, str] = {
    1: "Basic Concept of Economics and Allocation of Resources",
    2: "Microeconomics",
    3: "Macroeconomics",
    4: "Development Economics",
    5: "Economy of Nepal",
    6: "Quantitative Method in Economics",
}

CHAPTER_TITLES_EN: dict[str, dict[int, str]] = {
    "SCI": SCI_EN,
    "ACCOUNT": ACCOUNT_EN,
    "SOC": SOC_UNIT_EN,
    "COMP": COMP_EN,
    "ECON": ECON_EN,
}


def looks_devanagari(text: str | None) -> bool:
    if not text:
        return False
    return bool(_DEVANAGARI.search(text)) and not re.search(r"[A-Za-z]{3,}", text or "")


def english_title_for(subject_code: str, number: int, fallback: str | None = None) -> str | None:
    mapped = CHAPTER_TITLES_EN.get(subject_code, {}).get(number)
    if mapped:
        return mapped
    if fallback and fallback in SOC_LESSON_EN:
        return SOC_LESSON_EN[fallback]
    return None


def localize_title(
    subject_code: str,
    number: int,
    detected_title: str,
) -> tuple[str, str | None]:
    """Return (title_en, title_ne). Prefer official English; keep Nepali when detected."""
    en = english_title_for(subject_code, number, detected_title)
    if en:
        ne = detected_title if looks_devanagari(detected_title) else None
        return en, ne
    if looks_devanagari(detected_title):
        # Lesson-level social gloss
        gloss = SOC_LESSON_EN.get(detected_title.strip())
        if gloss:
            return gloss, detected_title
        return detected_title, detected_title
    return detected_title, None

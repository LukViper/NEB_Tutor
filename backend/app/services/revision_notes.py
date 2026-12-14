"""Revision notes per chapter/topic from the Grade 10 question-bank PDF.

Notes are exam-coaching packs: marks shape, question types, how to solve,
stepwise answer workflows (SCI / MATH / OPTMATH), and common mark losses.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any

from sqlalchemy.orm import Session, joinedload

from app.models import Chapter, Topic
from app.services.see_question_bank import (
    SEE_PAPERS,
    _HEADING_RE,
    _SKIP_HEADINGS,
    _clean_stem,
    _norm,
    _parse_section_questions,
    grid_summary,
    load_pdf_pages,
    paper_code,
    topic_weight,
)
from app.services.subject_language import resolve_teaching_language

logger = logging.getLogger(__name__)

_SOURCE = "Grade 10 Question Bank (NEBians, edition 1.0 · 2082) — study aid, not an official CDC/NEB paper."

_FACTS_RE = re.compile(
    r"(?is)\bFacts\.\s*(.+?)(?:\n(?:The |Which |Give |Write |What |Describe |Differentiate |A [A-Z])|\[\d+\]|ANSWERS|उत्तर)"
)
_TOPICS_RE = re.compile(r"(?is)TOPICS COVERED\s*(.+?)(?:\n[A-Z][^\n]{12,}|\nThe |\nHow )")
_ANSWER_SPLIT_RE = re.compile(r"(?im)^(?:ANSWERS|उत्तर)\b[^\n]*\n")
_NUMBERED_RE = re.compile(r"(?m)^(?:\d+|[०-९]+)[\.)]\s+")
_NEXT_HEADING_RE = re.compile(r"(?m)^\d+\.\d+\s+\S")
_FORMULA_RE = re.compile(
    r"[=∝≈]|:\s*\d|\d\s*:\s*\d|m s|kg |N m|Pa\b|J |W |Hz|Ω|cm²|m³|sin |cos |tan |"
    r"kg⁻|°C|HCF|LCM|P\s*=|F\s*=|V\s*=|I\s*=|E\s*=|A\s*=|S\s*=|C\s*=|H\s*=|"
    r"bill|VAT|compound|surface|volume|probability|mean|median|latent heat|specific heat",
    re.I,
)
_UNITISH_TITLE = re.compile(r"s⁻|cm²|kg m|→|grade point", re.I)
_BULLET_RE = re.compile(r"(?m)^\s*[•\-–]\s+")

# --- Exam coaching playbooks -------------------------------------------------

_QUESTION_TYPES: dict[str, list[dict[str, Any]]] = {
    "SCI": [
        {
            "marks": 1,
            "label": "MCQ / very short (1 mark)",
            "could_ask": "One fact, unit, definition keyword, or choose the correct option.",
            "how_to_solve": [
                "Read the stem once and underline the asked quantity (unit, name, ratio, order).",
                "Eliminate options that break a textbook fact or SI unit.",
                "Write only the required answer — one word, symbol, or letter.",
            ],
            "lose_marks": ["Changing the unit without converting", "Picking two options", "Leaving MCQ blank"],
        },
        {
            "marks": 2,
            "label": "Short answer (2 marks)",
            "could_ask": "Differentiate in two points, give reason, define + one example, state two uses.",
            "how_to_solve": [
                "Aim for two separate credit points (marker looks for two ticks).",
                "Use the pattern: statement → reason / definition → example.",
                "If asked to differentiate, write two clear contrast pairs.",
            ],
            "lose_marks": ["One long paragraph with only one idea", "Example without definition", "Mixing two points into one vague sentence"],
        },
        {
            "marks": 4,
            "label": "Long answer (4 marks)",
            "could_ask": "Describe a process, path, comparison, derivation, or labeled explanation.",
            "how_to_solve": [
                "Open with the formula / law / definition that unlocks the answer.",
                "Write four countable steps or four labeled parts (diagram + three points also works).",
                "End with the final statement, unit, or conclusion the question asks for.",
            ],
            "lose_marks": [
                "Skipping the formula or diagram when the question implies it",
                "Correct idea with no steps (marker cannot award 4)",
                "Missing SI unit or final boxed answer",
            ],
        },
    ],
    "MATH": [
        {
            "marks": 1,
            "label": "Recall / substitution (≈1 mark)",
            "could_ask": "Write a formula, find a simple value, or fill one blank in a multi-part item.",
            "how_to_solve": [
                "Write the exact formula from the chapter first.",
                "Substitute numbers carefully; keep brackets.",
                "State the answer with unit if the quantity has one.",
            ],
            "lose_marks": ["Formula missing even if arithmetic is right", "Wrong unit", "Arithmetic slip in substitution"],
        },
        {
            "marks": 3,
            "label": "Method / working (≈3 marks)",
            "could_ask": "Full working for arithmetic, algebra, mensuration, or a short geometry step.",
            "how_to_solve": [
                "Step 1: formula / given data.",
                "Step 2: substitution with units.",
                "Step 3: simplify and state the final answer clearly.",
            ],
            "lose_marks": [
                "Jumping to the final number with no working",
                "Mixing rate periods (half-yearly / yearly) in compound interest",
                "Leaving answer without unit (Rs, cm², …)",
            ],
        },
        {
            "marks": 4,
            "label": "Higher-ability / multi-step (≈4 marks)",
            "could_ask": "Linked parts, proof + numerical, construction, or a longer word problem.",
            "how_to_solve": [
                "List what is given and what is asked.",
                "Choose the formula / theorem; show each transformation on its own line.",
                "Check reasonableness (sign, size, unit) before finishing.",
            ],
            "lose_marks": [
                "Dropping a proof reason or construction step",
                "Using an unlabelled figure",
                "Stopping after finding an intermediate value",
            ],
        },
    ],
    "OPTMATH": [
        {
            "marks": 1,
            "label": "Recall (1 mark)",
            "could_ask": "Definition, formula, or a one-line evaluation.",
            "how_to_solve": ["Write the definition/formula exactly", "Substitute once", "Box the value"],
            "lose_marks": ["Incomplete definition", "Sign error"],
        },
        {
            "marks": 2,
            "label": "Short method (2 marks)",
            "could_ask": "Short derivation step, evaluate, or two-line working.",
            "how_to_solve": ["State the rule", "Apply it in one clean working block"],
            "lose_marks": ["Missing intermediate line the marker needs"],
        },
        {
            "marks": 3,
            "label": "Full method (3 marks)",
            "could_ask": "Standard OPTMATH method question (vector, matrix, trig graph, etc.).",
            "how_to_solve": [
                "Write the governing formula / identity.",
                "Show ordered algebra (do not skip rows).",
                "Conclude with the required form (exact value preferred).",
            ],
            "lose_marks": ["Calculator-only answer when exact form is expected", "Wrong quadrant / sign in trig"],
        },
        {
            "marks": 4,
            "label": "Long / proof (4 marks)",
            "could_ask": "Proof, two-triangle problem, or linked long item.",
            "how_to_solve": [
                "State what to prove / find.",
                "Use named theorems with reasons.",
                "Finish with ∴ and the proved statement.",
            ],
            "lose_marks": ["Proof without reasons", "Diagram without marks used in the proof"],
        },
    ],
    "SOC": [
        {
            "marks": 1,
            "label": "Very short (1 mark)",
            "could_ask": "One fact, year, name, or definition keyword.",
            "how_to_solve": ["Answer in one precise sentence or term"],
            "lose_marks": ["Extra irrelevant sentences that confuse the point"],
        },
        {
            "marks": 5,
            "label": "Short (5 marks)",
            "could_ask": "Explain with about five clear points.",
            "how_to_solve": ["Number 1–5 points", "One idea per point", "Add a short example where useful"],
            "lose_marks": ["Fewer than four solid points", "Repeating the same idea"],
        },
        {
            "marks": 8,
            "label": "Long (8 marks)",
            "could_ask": "Structured essay: meaning, causes, effects, measures.",
            "how_to_solve": [
                "Use headings: introduction → body points → conclusion.",
                "Keep Nepal-context examples when the unit is about Nepal.",
            ],
            "lose_marks": ["No structure", "Only listing without explanation"],
        },
    ],
    "COMP": [
        {
            "marks": 1,
            "label": "MCQ (1 mark)",
            "could_ask": "Term, output of a short code, or networking fact.",
            "how_to_solve": ["Trace code line by line if it is a program MCQ"],
            "lose_marks": ["Guessing output without tracing"],
        },
        {
            "marks": 2,
            "label": "Short (2 marks)",
            "could_ask": "Two differences, definition + example, name two tools.",
            "how_to_solve": ["Two separate points or a clean table of differences"],
            "lose_marks": ["One long vague paragraph"],
        },
        {
            "marks": 4,
            "label": "Long (4 marks)",
            "could_ask": "Program, SQL, scenario with four required elements.",
            "how_to_solve": [
                "List the four things the question asks for.",
                "For code: write working syntax and a short comment of purpose.",
            ],
            "lose_marks": ["Pseudo-code when real syntax was asked", "Missing one of the four parts"],
        },
    ],
}

_SOLUTION_WORKFLOWS: dict[str, dict[str, Any]] = {
    "SCI": {
        "title": "Science answer workflow (write like the marker pays)",
        "steps": [
            "Underline the command word: define / give reason / differentiate / describe / calculate.",
            "For calculation: formula → substitution with units → arithmetic → final answer + SI unit.",
            "For 2-mark reason: cause in one sentence, effect/result in the next.",
            "For 4-mark process: number four steps or label a diagram with four credit points.",
            "Re-read the question and tick that every asked part is answered.",
        ],
        "lose_marks": [
            "Correct science with no structure (hard to award full marks)",
            "Missing diagram/labels when the stem says draw / show / path",
            "Wrong or missing unit (Pa, J, °C, N, …)",
            "One mixed paragraph for a differentiate question",
        ],
    },
    "MATH": {
        "title": "Mathematics solution workflow",
        "steps": [
            "Write Given / To find (short).",
            "Write the formula or theorem on its own line.",
            "Substitute numbers; keep one operation per line.",
            "Simplify; box the final answer with unit (Rs, cm, cm², …).",
            "Quick check: does the size of the answer make sense?",
        ],
        "lose_marks": [
            "Final answer only — method marks gone",
            "Formula never written",
            "Unit missing on money, area, volume, interest",
            "Wrong n or r in compound interest / population / depreciation",
            "Venn regions not labelled when the question needs a diagram",
        ],
    },
    "OPTMATH": {
        "title": "Optional Mathematics solution workflow",
        "steps": [
            "Name the tool (identity, matrix rule, vector formula, continuity test, …).",
            "Apply the tool with every intermediate line shown.",
            "State restrictions (domain, determinant ≠ 0, continuity at a point).",
            "Conclude with the exact required form (exact value > rounded decimal unless asked).",
        ],
        "lose_marks": [
            "Skipping algebra rows the marker expects",
            "Sign / quadrant mistakes in trigonometry",
            "Proof without citing the reason for each step",
            "Using a calculator result when an exact surd/fraction is expected",
        ],
    },
}

_DEFAULT_TYPES = [
    {
        "marks": 1,
        "label": "1-mark recall",
        "could_ask": "A short fact or definition.",
        "how_to_solve": ["Answer in one clear sentence or term"],
        "lose_marks": ["Vague wording"],
    },
    {
        "marks": 2,
        "label": "2-mark short",
        "could_ask": "Two points or definition + example.",
        "how_to_solve": ["Write two numbered points"],
        "lose_marks": ["Only one point"],
    },
    {
        "marks": 4,
        "label": "4-mark long",
        "could_ask": "Structured long answer.",
        "how_to_solve": ["Four credit steps or a short structured paragraph"],
        "lose_marks": ["No structure"],
    },
]

_QUESTION_TYPES_NE: dict[str, list[dict[str, Any]]] = {
    "SCI": [
        {
            "marks": 1,
            "label": "वस्तुगत / अति छोटो (१ अंक)",
            "could_ask": "एक तथ्य, एकाइ, परिभाषाको शब्द, वा सही विकल्प छान्नु।",
            "how_to_solve": [
                "प्रश्नमा सोधिएको कुरा (एकाइ, नाम, अनुपात, क्रम) रेखांकन गर्नुहोस्।",
                "पाठ्यपुस्तकको तथ्य वा SI एकाइ नमिलेका विकल्प हटाउनुहोस्।",
                "एक शब्द, चिन्ह वा अक्षर मात्र लेख्नुहोस्।",
            ],
            "lose_marks": ["एकाइ रूपान्तरण नगरी बदल्नु", "दुई विकल्प छान्नु", "MCQ खाली छोड्नु"],
        },
        {
            "marks": 2,
            "label": "छोटो उत्तर (२ अंक)",
            "could_ask": "दुई बुँदामा फरक, कारण दिनु, परिभाषा + उदाहरण, दुई उपयोग।",
            "how_to_solve": [
                "दुई छुट्टाछुट्टै अंक मिल्ने बुँदा लेख्नुहोस्।",
                "ढाँचा: कथन → कारण / परिभाषा → उदाहरण।",
                "फरक सोधिएमा दुई स्पष्ट तुलना जोडी लेख्नुहोस्।",
            ],
            "lose_marks": ["एउटै विचारको लामो अनुच्छेद", "परिभाषा बिना उदाहरण", "दुई बुँदा एक अस्पष्ट वाक्यमा मिसाउनु"],
        },
        {
            "marks": 4,
            "label": "लामो उत्तर (४ अंक)",
            "could_ask": "प्रक्रिया, पथ, तुलना, व्युत्पत्ति वा लेबल सहित व्याख्या।",
            "how_to_solve": [
                "सुरुमा सूत्र / नियम / परिभाषा लेख्नुहोस्।",
                "चार गन्न मिल्ने चरण वा चार लेबल भाग लेख्नुहोस्।",
                "अन्त्यमा प्रश्नले मागेको निष्कर्ष वा SI एकाइ लेख्नुहोस्।",
            ],
            "lose_marks": [
                "आवश्यक सूत्र/चित्र छोड्नु",
                "ठीक विचार तर चरण नदेखाउनु",
                "SI एकाइ वा अन्तिम उत्तर छुट्नु",
            ],
        },
    ],
    "MATH": [
        {
            "marks": 1,
            "label": "स्मरण / प्रतिस्थापन (≈१ अंक)",
            "could_ask": "सूत्र लेख्नु, साधारण मान निकाल्नु, वा बहुभाग प्रश्नको एक खाली।",
            "how_to_solve": [
                "अध्यायको सही सूत्र पहिले लेख्नुहोस्।",
                "संख्या सावधानीपूर्वक राख्नुहोस्; कोष्ठक राख्नुहोस्।",
                "एकाइ भए अन्तिम उत्तरसँग लेख्नुहोस्।",
            ],
            "lose_marks": ["हिसाब ठीक भए पनि सूत्र नलेख्नु", "गलत एकाइ", "प्रतिस्थापनमा अंक गल्ती"],
        },
        {
            "marks": 3,
            "label": "विधि / कार्य (≈३ अंक)",
            "could_ask": "अंकगणित, बीजगणित, क्षेत्रफल/आयतन वा छोटो ज्यामिति चरण।",
            "how_to_solve": [
                "चरण १: सूत्र / दिइएको तथ्यांक।",
                "चरण २: एकाइसहित प्रतिस्थापन।",
                "चरण ३: सरल बनाई स्पष्ट अन्तिम उत्तर।",
            ],
            "lose_marks": [
                "कार्य नदेखाई अन्तिम अंक मात्र",
                "चक्रीय ब्याजमा अवधि/दर गल्ती",
                "रु., से.मी² जस्ता एकाइ छुट्नु",
            ],
        },
        {
            "marks": 4,
            "label": "उच्च क्षमता / बहुचरण (≈४ अंक)",
            "could_ask": "जोडिएका भाग, प्रमाण + संख्या, रचना, वा लामो शब्द समस्या।",
            "how_to_solve": [
                "दिइएको र खोज्नुपर्ने कुरा लेख्नुहोस्।",
                "सूत्र/प्रमेय छानी प्रत्येक रूपान्तरण छुट्टै लाइनमा देखाउनुहोस्।",
                "अन्त्यमा आकार, चिन्ह, एकाइ जाँच्नुहोस्।",
            ],
            "lose_marks": [
                "प्रमाणको कारण वा रचना चरण छोड्नु",
                "लेबल नभएको चित्र",
                "बीचको मानमै रोकिनु",
            ],
        },
    ],
    "OPTMATH": [
        {
            "marks": 1,
            "label": "स्मरण (१ अंक)",
            "could_ask": "परिभाषा, सूत्र, वा एक हरफको गणना।",
            "how_to_solve": ["परिभाषा/सूत्र ठीक लेख्नुहोस्", "एक पटक प्रतिस्थापन", "मान बक्स गर्नुहोस्"],
            "lose_marks": ["अधूरो परिभाषा", "चिन्हको गल्ती"],
        },
        {
            "marks": 2,
            "label": "छोटो विधि (२ अंक)",
            "could_ask": "छोटो व्युत्पत्ति, मूल्याङ्कन, वा दुई-लाइन कार्य।",
            "how_to_solve": ["नियम लेख्नुहोस्", "एक सफा कार्य ब्लकमा लागू गर्नुहोस्"],
            "lose_marks": ["मार्करले खोज्ने बीचको लाइन छुट्नु"],
        },
        {
            "marks": 3,
            "label": "पूर्ण विधि (३ अंक)",
            "could_ask": "मानक ऐच्छिक गणित विधि प्रश्न।",
            "how_to_solve": [
                "नियन्त्रक सूत्र / सर्वसमिका लेख्नुहोस्।",
                "क्रमबद्ध बीजगणित देखाउनुहोस्।",
                "मागिएको ठ्याक्कै रूपमा निष्कर्ष लेख्नुहोस्।",
            ],
            "lose_marks": ["ठीक मान चाहिँदा क्याल्कुलेटर मात्र", "त्रिकोणमितिमा चिन्ह/क्वाड्रन्ट गल्ती"],
        },
        {
            "marks": 4,
            "label": "लामो / प्रमाण (४ अंक)",
            "could_ask": "प्रमाण, दुई-त्रिभुज समस्या, वा जोडिएको लामो प्रश्न।",
            "how_to_solve": [
                "के प्रमाणित/खोज्ने हो लेख्नुहोस्।",
                "नामसहित प्रमेय र कारण लेख्नुहोस्।",
                "∴ सहित प्रमाणित कथनले टुङ्ग्याउनुहोस्।",
            ],
            "lose_marks": ["कारण बिना प्रमाण", "प्रमाणमा प्रयोग हुने चिह्न बिनाको चित्र"],
        },
    ],
    "SOC": [
        {
            "marks": 1,
            "label": "अति छोटो (१ अंक)",
            "could_ask": "एक तथ्य, वर्ष, नाम, वा परिभाषा शब्द।",
            "how_to_solve": ["एक स्पष्ट वाक्य वा पदमा उत्तर दिनुहोस्"],
            "lose_marks": ["अनावश्यक लामो लेखाइ"],
        },
        {
            "marks": 5,
            "label": "छोटो (५ अंक)",
            "could_ask": "करिब पाँच बुँदामा व्याख्या।",
            "how_to_solve": ["१–५ नम्बर बुँदा", "एक बुँदा एक विचार", "उपयुक्त ठाउँमा छोटो उदाहरण"],
            "lose_marks": ["चारभन्दा कम बलियो बुँदा", "एउटै विचार दोहोर्याउनु"],
        },
        {
            "marks": 8,
            "label": "लामो (८ अंक)",
            "could_ask": "संरचित निबन्ध: अर्थ, कारण, प्रभाव, उपाय।",
            "how_to_solve": [
                "शीर्षक: परिचय → मुख्य बुँदा → निष्कर्ष।",
                "नेपालसम्बन्धी एकाइमा नेपाल सन्दर्भ उदाहरण राख्नुहोस्।",
            ],
            "lose_marks": ["संरचना नहुनु", "सूची मात्र, व्याख्या नहुनु"],
        },
    ],
    "COMP": [
        {
            "marks": 1,
            "label": "MCQ (१ अंक)",
            "could_ask": "शब्द, छोटो कोडको आउटपुट, वा सञ्जाल तथ्य।",
            "how_to_solve": ["प्रोग्राम MCQ भए लाइनअनुसार ट्रेस गर्नुहोस्"],
            "lose_marks": ["ट्रेस नगरी अनुमान"],
        },
        {
            "marks": 2,
            "label": "छोटो (२ अंक)",
            "could_ask": "दुई फरक, परिभाषा + उदाहरण, दुई उपकरण नाम।",
            "how_to_solve": ["दुई छुट्टाछुट्टै बुँदा वा फरकको तालिका"],
            "lose_marks": ["एक अस्पष्ट अनुच्छेद"],
        },
        {
            "marks": 4,
            "label": "लामो (४ अंक)",
            "could_ask": "प्रोग्राम, SQL, वा चार तत्व भएको परिदृश्य।",
            "how_to_solve": [
                "प्रश्नले मागेका चार कुरा सूची बनाउनुहोस्।",
                "कोडमा चल्ने सिन्ट्याक्स र छोटो उद्देश्य लेख्नुहोस्।",
            ],
            "lose_marks": ["सिन्ट्याक्स माग्दा स्यूडोकोड मात्र", "चार भागमध्ये एक छुट्नु"],
        },
    ],
}

_SOLUTION_WORKFLOWS_NE: dict[str, dict[str, Any]] = {
    "SCI": {
        "title": "विज्ञान उत्तर लेख्ने क्रम (मार्करले अंक दिने शैली)",
        "steps": [
            "आदेश शब्द रेखांकन: परिभाषा / कारण / फरक / वर्णन / गणना।",
            "गणना: सूत्र → एकाइसहित प्रतिस्थापन → हिसाब → अन्तिम उत्तर + SI एकाइ।",
            "२ अंक कारण: एउटा वाक्यमा कारण, अर्कोमा प्रभाव/नतिजा।",
            "४ अंक प्रक्रिया: चार चरण नम्बर गर्नुहोस् वा चित्रमा चार अंक मिल्ने लेबल।",
            "प्रश्न फेरि पढी सबै भाग उत्तर भएको टिक गर्नुहोस्।",
        ],
        "lose_marks": [
            "ठीक विज्ञान तर संरचना नहुनु",
            "चित्र/लेबल मागेको ठाउँमा नहुनु",
            "गलत वा छुटेको एकाइ (Pa, J, °C, N, …)",
            "फरक प्रश्नमा मिसिएको अनुच्छेद",
        ],
    },
    "MATH": {
        "title": "गणित समाधान लेख्ने क्रम",
        "steps": [
            "दिइएको / खोज्नुपर्ने छोटकरीमा लेख्नुहोस्।",
            "सूत्र वा प्रमेय छुट्टै लाइनमा लेख्नुहोस्।",
            "संख्या राख्नुहोस्; एक लाइनमा एक कार्य।",
            "सरल बनाई एकाइसहित अन्तिम उत्तर बक्स गर्नुहोस्।",
            "उत्तरको आकार मिल्छ कि छिटो जाँच्नुहोस्।",
        ],
        "lose_marks": [
            "विधि बिना अन्तिम उत्तर मात्र",
            "सूत्र नै नलेख्नु",
            "पैसा, क्षेत्रफल, आयतन, ब्याजमा एकाइ छुट्नु",
            "चक्रीय ब्याज/जनसंख्या/मूल्यह्रासमा n वा r गल्ती",
            "आवश्यक भेन चित्रमा क्षेत्र लेबल नहुनु",
        ],
    },
    "OPTMATH": {
        "title": "ऐच्छिक गणित समाधान लेख्ने क्रम",
        "steps": [
            "प्रयोग गर्ने औजार नाम दिनुहोस् (सर्वसमिका, म्याट्रिक्स नियम, भेक्टर सूत्र, …)।",
            "हरेक बीचको लाइन देखाई लागू गर्नुहोस्।",
            "सीमा/सर्त लेख्नुहोस् (डोमेन, निर्धारक ≠ ०, निरन्तरता, …)।",
            "मागिएको ठ्याक्कै रूपमा निष्कर्ष लेख्नुहोस्।",
        ],
        "lose_marks": [
            "बीचका बीजगणित लाइन छोड्नु",
            "त्रिकोणमितिमा चिन्ह/क्वाड्रन्ट गल्ती",
            "प्रत्येक चरणको कारण बिना प्रमाण",
            "ठीक surd/भिन्न चाहिँदा दशमलव मात्र",
        ],
    },
}

_DEFAULT_TYPES_NE = [
    {
        "marks": 1,
        "label": "१ अंक स्मरण",
        "could_ask": "छोटो तथ्य वा परिभाषा।",
        "how_to_solve": ["एक स्पष्ट वाक्य वा पदमा उत्तर"],
        "lose_marks": ["अस्पष्ट शब्द"],
    },
    {
        "marks": 2,
        "label": "२ अंक छोटो",
        "could_ask": "दुई बुँदा वा परिभाषा + उदाहरण।",
        "how_to_solve": ["दुई नम्बर बुँदा लेख्नुहोस्"],
        "lose_marks": ["एउटा मात्र बुँदा"],
    },
    {
        "marks": 4,
        "label": "४ अंक लामो",
        "could_ask": "संरचित लामो उत्तर।",
        "how_to_solve": ["चार अंक मिल्ने चरण वा संरचित अनुच्छेद"],
        "lose_marks": ["संरचना नहुनु"],
    },
]


def _lang_key(language: str | None) -> str:
    return "ne" if (language or "").strip().lower().startswith("ne") else "en"


def _ok_heading(title: str) -> bool:
    t = title.strip()
    low = t.lower()
    if low in _SKIP_HEADINGS:
        return False
    if _UNITISH_TITLE.search(t):
        return False
    if re.match(r"^[\d.→+\-×÷=≤≥\s]+$", t):
        return False
    letters = len(re.findall(r"[A-Za-z\u0900-\u097F]", t))
    if letters < 4 or len(t) > 90:
        return False
    if low.startswith(("for c+", "three answers", "two answers", "and the update")):
        return False
    return True


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.।])\s+", re.sub(r"\s+", " ", text).strip())
    out: list[str] = []
    for p in parts:
        p = p.strip(" •")
        if 24 <= len(p) <= 280:
            out.append(p)
    return out


def _parse_answers(body: str) -> list[str]:
    match = _ANSWER_SPLIT_RE.search(body)
    if not match:
        return []
    rest = body[match.end() :]
    cut = _NEXT_HEADING_RE.search(rest)
    if cut:
        rest = rest[: cut.start()]
    chunks = _NUMBERED_RE.split(rest)
    answers: list[str] = []
    for chunk in chunks[1:]:
        text = _clean_stem(chunk)
        text = re.sub(r"\s+", " ", text).strip()
        if 8 <= len(text) <= 900:
            answers.append(text)
    return answers


def _facts_block(body: str) -> str:
    match = _FACTS_RE.search(body)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip()
    return ""


def _topics_covered(body: str) -> list[str]:
    match = _TOPICS_RE.search(body)
    if not match:
        return []
    blob = match.group(1)
    items: list[str] = []
    for line in blob.splitlines():
        line = _BULLET_RE.sub("", line).strip(" •")
        line = re.sub(r"\s+", " ", line)
        if 8 <= len(line) <= 90 and not line.lower().startswith("how to use"):
            items.append(line)
    return items[:10]


def _formulas_from(text: str) -> list[str]:
    if not text:
        return []
    bits = re.split(r"[;•]|(?<=\.)\s+", text)
    out: list[str] = []
    seen: set[str] = set()
    for bit in bits:
        bit = re.sub(r"\s+", " ", bit).strip(" .")
        if 8 <= len(bit) <= 180 and _FORMULA_RE.search(bit):
            key = bit.lower()
            if key not in seen:
                seen.add(key)
                out.append(bit)
    return out


def _heading_blocks() -> list[dict[str, Any]]:
    pages = load_pdf_pages()
    if not pages:
        return []
    page_map = dict(pages)
    headings: list[tuple[int, int, int, str]] = []
    for page, text in pages:
        for match in _HEADING_RE.finditer(text):
            title = re.sub(r"\s+", " ", match.group(3)).strip()
            if not _ok_heading(title):
                continue
            headings.append((page, int(match.group(1)), int(match.group(2)), title))

    blocks: list[dict[str, Any]] = []
    for i, (page, unit, _sec, title) in enumerate(headings):
        end_page = headings[i + 1][0] if i + 1 < len(headings) else min(page + 3, pages[-1][0])
        blob = "\n".join(page_map.get(p, "") for p in range(page, end_page + 1))
        start = blob.find(title)
        if start >= 0:
            blob = blob[start:]
        next_title = headings[i + 1][3] if i + 1 < len(headings) else None
        if next_title:
            nxt = blob.find(next_title, len(title) + 2)
            if nxt > 0:
                blob = blob[:nxt]
        questions = _parse_section_questions(blob)
        answers = _parse_answers(blob)
        qa: list[dict[str, Any]] = []
        for idx, q in enumerate(questions):
            ans = answers[idx] if idx < len(answers) else ""
            qa.append(
                {
                    "question": q["stem"],
                    "answer": ans,
                    "marks": q["marks"],
                    "kind": "mcq" if q["marks"] <= 1 else "written",
                }
            )
        blocks.append(
            {
                "heading": title,
                "key": _norm(title),
                "unit": unit,
                "facts": _facts_block(blob),
                "topics": _topics_covered(blob),
                "qa": qa,
            }
        )
    return blocks


@lru_cache(maxsize=1)
def load_revision_index() -> dict[str, list[dict[str, Any]]]:
    index: dict[str, list[dict[str, Any]]] = {}
    for block in _heading_blocks():
        if not (block["facts"] or block["qa"] or block["topics"]):
            continue
        index.setdefault(block["key"], []).append(block)
    return index


def _score_key(key: str, needles: list[str]) -> int:
    score = 0
    kset = set(key.split())
    for n in needles:
        if not n or len(n) < 3:
            continue
        if n == key:
            score = max(score, 100)
        elif n in key or key in n:
            score = max(score, 80)
        else:
            overlap = len(set(n.split()) & kset)
            if overlap and overlap >= min(2, len(n.split())):
                score = max(score, 40 + overlap * 10)
    return score


def match_revision_blocks(
    chapter_title: str,
    topic_title: str | None = None,
    *,
    extra_titles: list[str] | None = None,
) -> list[dict[str, Any]]:
    index = load_revision_index()
    needles = [_norm(t) for t in (chapter_title, topic_title, *(extra_titles or [])) if t]
    needles = [n for n in needles if len(n) >= 3]
    if not needles or not index:
        return []
    ranked: list[tuple[int, dict[str, Any]]] = []
    for key, blocks in index.items():
        score = _score_key(key, needles)
        if score:
            for block in blocks:
                ranked.append((score, block))
    ranked.sort(key=lambda x: -x[0])
    return [b for _s, b in ranked[:6]]


def _merge_blocks(blocks: list[dict[str, Any]]) -> dict[str, Any]:
    points: list[str] = []
    formulas: list[str] = []
    topics: list[str] = []
    qa: list[dict[str, Any]] = []
    seen_q: set[str] = set()
    seen_p: set[str] = set()
    for block in blocks:
        for t in block.get("topics") or []:
            if t.lower() not in seen_p:
                seen_p.add(t.lower())
                topics.append(t)
        facts = block.get("facts") or ""
        for sent in _sentences(facts):
            if sent.lower() not in seen_p:
                seen_p.add(sent.lower())
                points.append(sent)
        formulas.extend(_formulas_from(facts))
        for item in block.get("qa") or []:
            key = item["question"].lower()
            if key in seen_q:
                continue
            seen_q.add(key)
            qa.append(item)
            if item.get("answer") and item.get("marks", 0) >= 2:
                first = _sentences(item["answer"])
                if first and first[0].lower() not in seen_p and len(points) < 14:
                    seen_p.add(first[0].lower())
                    points.append(first[0])
    qa.sort(key=lambda x: (0 if x["marks"] <= 1 else 1, -x["marks"]))
    uniq_f: list[str] = []
    seen_f: set[str] = set()
    for f in formulas:
        k = f.lower()
        if k not in seen_f:
            seen_f.add(k)
            uniq_f.append(f)
    return {
        "topics": topics[:12],
        "points": points[:12],
        "formulas": uniq_f[:12],
        "qa": qa[:16],
    }


def _textbook_extras(db: Session, chapter: Chapter, topic: Topic | None) -> tuple[list[str], list[str]]:
    points: list[str] = []
    formulas: list[str] = []
    for blob in (
        (topic.learning_objectives if topic else None),
        (topic.definitions if topic else None),
        chapter.learning_objectives,
    ):
        if blob:
            points.extend(_sentences(blob)[:4])
    for blob in ((topic.formulas if topic else None),):
        if blob:
            formulas.extend(_formulas_from(blob) or [re.sub(r"\s+", " ", blob).strip()[:180]])
    if len(points) >= 4:
        return points, formulas
    try:
        from app.services.rag import retrieve_passages

        passages = retrieve_passages(
            chapter.title_en,
            subject_id=chapter.subject_id,
            chapter_id=chapter.id,
            topic_id=topic.id if topic else None,
            verified_only=True,
            top_k=4,
            db=db,
            chapter_title_en=chapter.title_en,
            chapter_title_ne=chapter.title_ne,
            lock_subject=True,
        )
        title_tokens = set(_norm(chapter.title_en).split())
        for p in passages:
            for sent in _sentences(p.get("content") or ""):
                tokens = set(_norm(sent).split())
                if title_tokens & tokens:
                    points.append(sent)
                if len(points) >= 8:
                    break
    except Exception:  # noqa: BLE001
        logger.debug("Textbook extras for notes failed", exc_info=True)
    return points, formulas


def _types_table(code: str, language: str) -> list[dict[str, Any]]:
    if _lang_key(language) == "ne":
        return _QUESTION_TYPES_NE.get(code) or _DEFAULT_TYPES_NE
    return _QUESTION_TYPES.get(code) or _DEFAULT_TYPES


def _closest_type(code: str, marks: float, language: str = "en") -> dict[str, Any]:
    types = _types_table(code, language)
    return min(types, key=lambda t: abs(float(t["marks"]) - float(marks)))


def _enrich_qa(
    code: str,
    items: list[dict[str, Any]],
    chapter_title: str,
    *,
    language: str = "en",
) -> list[dict[str, Any]]:
    ne = _lang_key(language) == "ne"
    out: list[dict[str, Any]] = []
    for item in items:
        marks = float(item.get("marks") or 1)
        tip = _closest_type(code, marks, language)
        steps = list(tip.get("how_to_solve") or [])
        answer = (item.get("answer") or "").strip()
        if answer and marks >= 2:
            cue = "नमूना उत्तर संकेत" if ne else "Model answer cue"
            steps = steps + [f"{cue}: {answer[:220]}{'…' if len(answer) > 220 else ''}"]
        mark_txt = int(marks) if marks == int(marks) else marks
        if ne:
            ask_prompt = (
                f"{chapter_title} मा यो {mark_txt} अंकको SEE शैलीको प्रश्न हो:\n"
                f"{item.get('question')}\n"
                "प्रश्नले के मागेको हो बुझाउनुहोस्, अनि पूर्ण अंक आउने उत्तर चरणबद्ध देखाउनुहोस्। नेपालीमा उत्तर दिनुहोस्।"
            )
        else:
            ask_prompt = (
                f"In {chapter_title}, this is a {mark_txt}-mark SEE-style question:\n"
                f"{item.get('question')}\n"
                "Explain what the question is asking, then show how to write a full-mark answer step by step."
            )
        out.append(
            {
                **item,
                "type_label": tip.get("label"),
                "how_to_solve": steps,
                "lose_marks": list(tip.get("lose_marks") or [])[:4],
                "ask_tutor_prompt": ask_prompt,
            }
        )
    return out


def _question_types_for(code: str, language: str = "en") -> list[dict[str, Any]]:
    types = _types_table(code, language)
    return [
        {
            "marks": t["marks"],
            "label": t["label"],
            "could_ask": t["could_ask"],
            "how_to_solve": list(t["how_to_solve"]),
            "lose_marks": list(t.get("lose_marks") or []),
        }
        for t in types
    ]


def _workflow_for(code: str, language: str = "en") -> dict[str, Any] | None:
    table = _SOLUTION_WORKFLOWS_NE if _lang_key(language) == "ne" else _SOLUTION_WORKFLOWS
    flow = table.get(code)
    if not flow:
        return None
    return {
        "title": flow["title"],
        "steps": list(flow["steps"]),
        "lose_marks": list(flow["lose_marks"]),
    }


def _points_with_prompts(
    points: list[str],
    chapter_title: str,
    *,
    language: str = "en",
) -> list[dict[str, str]]:
    ne = _lang_key(language) == "ne"
    out: list[dict[str, str]] = []
    for p in points:
        if ne:
            out.append(
                {
                    "text": p,
                    "ask_meaning": (
                        f"{chapter_title} अध्यायमा यो बुँदाको अर्थ कक्षा १० स्तरको सजिलो नेपालीमा बुझाउनुहोस्।\n\n{p}"
                    ),
                    "ask_how_to_write": (
                        f"{chapter_title} मा SEE उत्तरमा पूर्ण अंक आउने गरी यो विचार कसरी लेख्ने हो "
                        f"नमूनासहित देखाउनुहोस्। नेपालीमा लेख्नुहोस्।\n\n{p}"
                    ),
                }
            )
        else:
            out.append(
                {
                    "text": p,
                    "ask_meaning": (
                        f"In the chapter {chapter_title}, what does this point mean in simple Grade 10 language?\n\n{p}"
                    ),
                    "ask_how_to_write": (
                        f"In {chapter_title}, how should I write this idea in an SEE answer to get full marks?\n\n{p}"
                    ),
                }
            )
    return out


def _pick_title(en: str | None, ne: str | None, language: str) -> str:
    if _lang_key(language) == "ne" and (ne or "").strip():
        return ne.strip()
    return (en or ne or "").strip()


def _exam_shape_text(
    *,
    code: str,
    subject_code: str,
    chapter_title: str,
    weight: dict[str, Any] | None,
    language: str,
) -> str:
    if _lang_key(language) != "ne":
        bits = [grid_summary(subject_code, chapter_title)]
        if weight and weight.get("marks"):
            bits.append(
                f"This topic/area carries about {weight['marks']} of {weight['paper_total']} marks "
                f"on the written paper ({weight['shape']})."
            )
        return "\n".join(bits)

    paper = SEE_PAPERS.get(code, SEE_PAPERS["GENERIC"])
    lines = [
        f"SEE {code} लिखित परीक्षा: {paper.get('external_marks', 75)} अंक"
        + (f", {paper.get('minutes')} मिनेट" if paper.get("minutes") else "")
        + "।"
    ]
    for g in paper.get("groups") or []:
        each = f" × {g['marks_each']}" if g.get("marks_each") else ""
        lines.append(f"  समूह {g['code']}: {g['count']} {g['kind']}{each} = {g['total']}")
    if weight and weight.get("marks"):
        lines.append(
            f"यो विषय/क्षेत्र लिखित पत्रमा करिब {weight['marks']} / {weight['paper_total']} अंक बोक्छ "
            f"({weight['shape']})।"
        )
    elif paper.get("item_hint"):
        lines.append(str(paper["item_hint"]))
    return "\n".join(lines)


def build_revision_notes(
    db: Session,
    *,
    chapter_id: int | None = None,
    topic_id: int | None = None,
    language: str | None = None,
) -> dict[str, Any]:
    topic: Topic | None = None
    chapter: Chapter | None = None
    if topic_id is not None:
        topic = (
            db.query(Topic)
            .options(joinedload(Topic.chapter).joinedload(Chapter.subject))
            .filter(Topic.id == topic_id)
            .first()
        )
        if not topic:
            raise ValueError("Topic not found")
        chapter = topic.chapter
    elif chapter_id is not None:
        chapter = (
            db.query(Chapter)
            .options(joinedload(Chapter.subject), joinedload(Chapter.topics))
            .filter(Chapter.id == chapter_id)
            .first()
        )
        if not chapter:
            raise ValueError("Chapter not found")
        topic = chapter.topics[0] if chapter.topics else None
    else:
        raise ValueError("chapter_id or topic_id is required")

    subject = chapter.subject
    code = paper_code(subject.code)
    lang = resolve_teaching_language(subject_code=subject.code, user_language=language or "en")
    ne = _lang_key(lang) == "ne"
    chapter_title = _pick_title(chapter.title_en, chapter.title_ne, lang)
    topic_title = (
        _pick_title(topic.title_en, topic.title_ne, lang)
        if topic
        else chapter_title
    )
    subject_name = _pick_title(subject.name_en, subject.name_ne, lang)

    extra = [chapter.title_ne or "", topic.title_en if topic else "", topic.title_ne if topic else ""]
    extra = [t for t in extra if t]
    blocks = match_revision_blocks(chapter.title_en, topic.title_en if topic else None, extra_titles=extra)
    merged = _merge_blocks(blocks)
    extra_points, extra_formulas = _textbook_extras(db, chapter, topic)
    points = merged["points"]
    formulas = merged["formulas"]
    topics = merged["topics"]
    for p in extra_points:
        if p.lower() not in {x.lower() for x in points}:
            points.append(p)
        if len(points) >= 12:
            break
    for f in extra_formulas:
        if f.lower() not in {x.lower() for x in formulas}:
            formulas.append(f)

    if not topics and chapter_title:
        topics = [chapter_title]
        if topic and topic_title and _norm(topic_title) != _norm(chapter_title):
            topics.append(topic_title)
    elif ne and chapter.title_ne:
        # Prefer Nepali chapter title at the top of the topic list when available.
        topics = [chapter.title_ne] + [t for t in topics if _norm(t) != _norm(chapter.title_ne)]

    weight = topic_weight(subject.code, chapter.title_en)
    paper = SEE_PAPERS.get(code, SEE_PAPERS["GENERIC"])
    topic_marks = weight.get("marks") if weight else None
    exam_shape = _exam_shape_text(
        code=code,
        subject_code=subject.code,
        chapter_title=chapter.title_en,
        weight=weight,
        language=lang,
    )

    questions = _enrich_qa(code, merged["qa"][:14], chapter_title, language=lang)
    workflow = _workflow_for(code, lang)
    q_types = _question_types_for(code, lang)

    if ne:
        source = (
            "कक्षा १० प्रश्न बैंक (NEBians, संस्करण १.० · २०८२) — अध्ययन सहयोगी सामग्री; "
            "आधिकारिक CDC/NEB प्रश्नपत्र होइन।"
        )
        if code in {"ECON", "ACCOUNT"}:
            empty = (
                "यो विषय कक्षा १० प्रश्न बैंक PDF मा छैन। "
                "अहिलेका लागि CDC पाठ्यपुस्तकसँग Tutor र Practice प्रयोग गर्नुहोस्।"
            )
        else:
            empty = "यो विषयका लागि अहिले मिल्दो पुनरावृत्ति प्याक छैन।"
        tutor_hints = {
            "ask_topic": (
                f"{chapter_title} का महत्वपूर्ण SEE बुँदा र अंक कसरी दिइन्छ भनेर नेपालीमा सिकाउनुहोस्।"
            ),
            "ask_workflow": (
                f"{subject_name} को {chapter_title} मा पूर्ण अंक आउने उत्तर चरणबद्ध देखाउनुहोस् "
                f"र विद्यार्थीले प्रायः कहाँ अंक गुमाउँछन् भन्नुहोस्। नेपालीमा लेख्नुहोस्।"
            ),
        }
    else:
        source = _SOURCE
        if code in {"ECON", "ACCOUNT"}:
            empty = (
                "This subject is not covered in the Grade 10 question-bank PDF. "
                "Use Tutor and Practice with the CDC textbook for now."
            )
        else:
            empty = "No matching revision pack yet for this topic."
        tutor_hints = {
            "ask_topic": f"Teach me the important SEE points for {chapter_title} and how marks are awarded.",
            "ask_workflow": (
                f"Show me the step-by-step way to write full-mark answers for {chapter_title} "
                f"in {subject_name}, and where students usually lose marks."
            ),
        }

    from_bank = bool(blocks)
    return {
        "subject_id": subject.id,
        "subject_code": code,
        "subject_name": subject_name,
        "chapter_id": chapter.id,
        "chapter_number": chapter.number,
        "chapter_title": chapter_title,
        "topic_id": topic.id if topic else None,
        "topic_title": topic_title,
        "language": lang,
        "source": source,
        "from_question_bank": from_bank,
        "exam_shape": exam_shape,
        "topic_marks": topic_marks,
        "paper_total": paper.get("external_marks"),
        "important_topics": topics[:12] or [chapter_title],
        "important_points": points[:12],
        "point_cards": _points_with_prompts(points[:12], chapter_title, language=lang),
        "formulas": formulas[:12],
        "question_types": q_types,
        "solution_workflow": workflow,
        "questions": questions,
        "tutor_hints": tutor_hints,
        "empty_reason": None if (points or formulas or questions or workflow) else empty,
    }

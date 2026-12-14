"""Revision notes from the Grade 10 question-bank PDF."""

from app.models import Chapter, Subject
from app.services.revision_notes import (
    build_revision_notes,
    load_revision_index,
    match_revision_blocks,
)


def test_question_bank_index_has_science_units():
    index = load_revision_index()
    assert index
    keys = " ".join(index)
    assert "heredity" in keys
    assert "honey bee" in keys


def test_heredity_notes_have_facts_formulas_and_answers():
    blocks = match_revision_blocks("Heredity")
    assert blocks
    merged_facts = " ".join(b.get("facts") or "" for b in blocks).lower()
    assert "mendel" in merged_facts
    qa = [item for b in blocks for item in b["qa"]]
    assert qa
    joined_q = " ".join(q["question"].lower() for q in qa)
    assert "facts." not in joined_q
    assert "father of genetics" in joined_q or "segregation" in joined_q or "punnett" in joined_q
    answered = [q for q in qa if q["answer"]]
    assert answered
    joined = " ".join(q["answer"].lower() for q in answered)
    assert "mendel" in joined or "pea" in joined or "chromosome" in joined or "(b)" in joined or "(c)" in joined


def test_pressure_or_heat_extracts_formulaish_facts():
    heat = match_revision_blocks("Heat")
    pressure = match_revision_blocks("Pressure")
    facts = " ".join((b.get("facts") or "") for b in heat + pressure)
    assert facts
    assert any(ch in facts for ch in ("=", "J", "Pa", "°", "heat", "pressure", "force"))


def test_chapter_notes_api(db_session, client):
    sci = db_session.query(Subject).filter(Subject.code == "SCI-SAMPLE").one()
    chapter = Chapter(
        subject_id=sci.id,
        number=99,
        title_en="Heredity",
        title_ne="वंशानुक्रम",
        sort_order=99,
    )
    db_session.add(chapter)
    db_session.commit()
    resp = client.get(f"/api/chapters/{chapter.id}/notes")
    assert resp.status_code == 200
    data = resp.json()
    assert data["from_question_bank"] is True
    assert data["important_points"]
    assert data["questions"]
    assert data["question_types"]
    assert data["solution_workflow"]
    assert data["solution_workflow"]["steps"]
    assert data["point_cards"]
    assert data["point_cards"][0]["ask_meaning"]
    assert any(q.get("answer") for q in data["questions"])
    assert any(q.get("how_to_solve") for q in data["questions"])
    payload = build_revision_notes(db_session, chapter_id=chapter.id)
    assert "Mendel" in " ".join(payload["important_points"]) or "mendel" in " ".join(
        payload["important_points"]
    ).lower()


def test_math_notes_include_solution_workflow(db_session, client):
    math = db_session.query(Subject).filter(Subject.code == "MATH-SAMPLE").one()
    chapter = Chapter(
        subject_id=math.id,
        number=99,
        title_en="Sets",
        sort_order=99,
    )
    db_session.add(chapter)
    db_session.commit()
    data = client.get(f"/api/chapters/{chapter.id}/notes").json()
    assert data["subject_code"] == "MATH"
    assert data["solution_workflow"]
    assert any("formula" in s.lower() for s in data["solution_workflow"]["steps"])
    assert data["question_types"]


def test_notes_respect_language_query(db_session, client):
    sci = db_session.query(Subject).filter(Subject.code == "SCI-SAMPLE").one()
    chapter = Chapter(
        subject_id=sci.id,
        number=98,
        title_en="Heat",
        title_ne="ताप",
        sort_order=98,
    )
    db_session.add(chapter)
    db_session.commit()
    en = client.get(f"/api/chapters/{chapter.id}/notes", params={"language": "en"}).json()
    ne = client.get(f"/api/chapters/{chapter.id}/notes", params={"language": "ne"}).json()
    assert en["language"] == "en"
    assert ne["language"] == "ne"
    assert ne["chapter_title"] == "ताप"
    assert "क्रम" in (ne.get("solution_workflow") or {}).get("title", "")
    assert any("अंक" in (t.get("label") or "") for t in ne.get("question_types") or [])
    assert "नेपाली" in (ne.get("tutor_hints") or {}).get("ask_topic", "")

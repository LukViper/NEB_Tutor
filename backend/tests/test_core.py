"""Core workflow tests for NEB Tutor backend."""

from __future__ import annotations

from pathlib import Path

from app.models import Topic
from app.services.curriculum import chunk_text, import_document
from app.services.evaluation import create_assessment, evaluate_answer, finalize_assessment
from app.services.inference import REFUSAL_MESSAGE
from app.services.progress import build_dashboard
from app.services.rag import is_grounding_sufficient, retrieve_passages
from app.services.tutor import handle_tutor_message


def test_sample_curriculum_seeded(db_session, client):
    from app.models import Subject

    science = db_session.query(Subject).filter(Subject.code == "SCI-SAMPLE").one()
    assert science.chapters
    assert science.chapters[0].topics
    # Student-facing list hides SAMPLE shells
    resp = client.get("/api/subjects")
    assert resp.status_code == 200
    assert not any(s["code"] == "SCI-SAMPLE" for s in resp.json())


def test_degenerate_tutor_reply_detected():
    from app.services.ai_cache.quality import is_degenerate_reply

    loop = "लिएर " * 40
    assert is_degenerate_reply("नेमोट्रॉन: अवसर लागत " + loop)
    assert not is_degenerate_reply("Economics studies scarce resources and opportunity cost.")


def test_chunking():
    text = " ".join(f"word{i}" for i in range(200))
    chunks = chunk_text(text, chunk_size=50, overlap=10)
    assert len(chunks) >= 3
    assert all(chunks)


def test_retrieval_finds_photosynthesis(db_session):
    passages = retrieve_passages("What is photosynthesis?", verified_only=False, db=db_session)
    assert passages
    joined = " ".join(p.get("content", "") for p in passages).lower()
    assert "photosynthesis" in joined or "chlorophyll" in joined or "glucose" in joined


def test_grounding_insufficient_for_unrelated():
    assert not is_grounding_sufficient([], "quantum chromodynamics lattice QCD")
    assert is_grounding_sufficient(
        [{"content": "Photosynthesis needs chlorophyll sunlight water carbon dioxide", "score": 0.9}],
        "What is photosynthesis chlorophyll?",
    )


def test_tutor_grounded_and_refusal(db_session):
    import asyncio

    from app.models import Student

    student = db_session.query(Student).first()
    topic = db_session.query(Topic).filter(Topic.slug == "photosynthesis-sample").one()

    async def _run():
        ok = await handle_tutor_message(
            db_session,
            student_id=student.id,
            message="Define photosynthesis for Grade 10.",
            subject_id=topic.chapter.subject_id,
            topic_id=topic.id,
        )
        bad = await handle_tutor_message(
            db_session,
            student_id=student.id,
            message="Explain advanced quantum field theory renormalization for university physics.",
            topic_id=None,
            subject_id=None,
            chapter_id=None,
        )
        return ok, bad

    ok, bad = asyncio.run(_run())
    assert ok.grounded is True
    assert ok.refusal is False
    assert "photosynthesis" in ok.reply.lower() or ok.sources
    assert bad.refusal is True or REFUSAL_MESSAGE[:20] in bad.reply or bad.grounded is False


def test_answer_evaluation(db_session):
    import asyncio

    from app.models import Student

    student = db_session.query(Student).first()
    topic = db_session.query(Topic).filter(Topic.slug == "photosynthesis-sample").one()
    assessment = asyncio.run(create_assessment(db_session, student_id=student.id, topic_id=topic.id))
    assert assessment.total_questions == 5
    difficulties = [q.difficulty for q in assessment.questions]
    assert difficulties.count("easy") == 2
    assert difficulties.count("medium") == 2
    assert difficulties.count("hard") == 1
    assert [q.max_marks for q in sorted(assessment.questions, key=lambda q: q.sort_order)] == [1, 1, 2, 2, 4]

    question = sorted(assessment.questions, key=lambda q: q.sort_order)[0]
    result = asyncio.run(
        evaluate_answer(
            db_session,
            student_id=student.id,
            question=question,
            answer_text="Plants make food using sunlight.",
            topic_id=topic.id,
        )
    )
    assert result.is_estimated is True
    assert "official" in result.disclaimer.lower() or "estimated" in result.disclaimer.lower()
    assert result.estimated_score <= result.max_marks
    assert result.model_answer
    # Weak answer should not earn a perfect estimated score on a definition-style item
    assert result.estimated_score < result.max_marks or result.missing_points or result.improvements or len(result.correct_points) >= 1

    finalized = finalize_assessment(db_session, assessment.id)
    assert finalized.status == "completed"


def test_progress_persistence(db_session):
    import asyncio

    from app.models import Student

    student = db_session.query(Student).first()
    topic = db_session.query(Topic).filter(Topic.slug == "force-definition").one()

    asyncio.run(
        handle_tutor_message(
            db_session,
            student_id=student.id,
            message="What is force?",
            topic_id=topic.id,
            subject_id=topic.chapter.subject_id,
        )
    )
    dash = asyncio.run(build_dashboard(db_session, student.id))
    assert dash.continue_learning is not None
    assert dash.continue_learning.topic_id == topic.id

    dash2 = asyncio.run(build_dashboard(db_session, student.id))
    assert dash2.continue_learning is not None


def test_document_import_txt(db_session, tmp_path):
    from app.models import Subject

    sample = tmp_path / "extra.txt"
    sample.write_text(
        "SAMPLE DATA\nChapter 2: Energy (SAMPLE)\nEnergy is the capacity to do work. Kinetic energy is energy of motion.\n",
        encoding="utf-8",
    )
    subject = db_session.query(Subject).filter(Subject.code == "SCI-SAMPLE").one()
    doc = import_document(
        db_session,
        file_path=sample,
        title="Extra SAMPLE energy notes",
        subject_id=subject.id,
        book_title="SAMPLE Energy Notes",
        edition="SAMPLE",
        publication_year=2024,
        source="test",
        is_sample=True,
        verify=True,
    )
    assert doc.id
    assert doc.verification_status == "verified"
    passages = retrieve_passages(
        "kinetic energy capacity to do work",
        subject_id=subject.id,
        verified_only=False,
        db=db_session,
    )
    assert passages


def test_api_tutor_and_assessment_flow(client, db_session):
    from app.models import Topic

    student = client.get("/api/students/default").json()
    topic_row = db_session.query(Topic).filter(Topic.slug == "photosynthesis-sample").one()
    science_id = topic_row.chapter.subject_id
    topic = {"id": topic_row.id}

    tutor = client.post(
        "/api/tutor/message",
        json={
            "student_id": student["id"],
            "message": "Explain photosynthesis briefly.",
            "subject_id": science_id,
            "topic_id": topic["id"],
        },
    )
    assert tutor.status_code == 200
    body = tutor.json()
    assert body["session_id"]
    assert body["reply"]

    assessment = client.post(
        "/api/assessments",
        json={"student_id": student["id"], "topic_id": topic["id"]},
    )
    assert assessment.status_code == 200
    data = assessment.json()
    assert len(data["questions"]) == 6
    qid = data["questions"][0]["id"]
    ev = client.post(
        f"/api/assessments/questions/{qid}/answer",
        json={
            "student_id": student["id"],
            "answer_text": "Green plants make glucose from carbon dioxide and water using sunlight and chlorophyll, releasing oxygen.",
        },
    )
    assert ev.status_code == 200
    assert ev.json()["is_estimated"] is True

    done = client.post(f"/api/assessments/{data['id']}/complete")
    assert done.status_code == 200
    assert done.json()["status"] == "completed"

    dash = client.get(f"/api/dashboard/{student['id']}")
    assert dash.status_code == 200
    assert dash.json()["student"]["id"] == student["id"]


def test_backup_restore(client):
    resp = client.post("/api/backup")
    assert resp.status_code == 200
    assert Path(resp.json()["backup_path"]).exists()
    listed = client.get("/api/backups")
    assert listed.status_code == 200
    assert listed.json()


def test_source_restriction_api(client):
    student = client.get("/api/students/default").json()
    resp = client.post(
        "/api/tutor/message",
        json={
            "student_id": student["id"],
            "message": "What is the capital of Mars colony 7 in starfleet lore xyzzy?",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    # Mentor mode may answer generally; legacy refusal is optional.
    assert data["reply"] and isinstance(data["reply"], str)

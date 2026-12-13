from app.services.subject_language import (
    resolve_teaching_language,
    teaching_language_for_subject_code,
)


def test_english_subject_forces_english():
    assert teaching_language_for_subject_code("ENG") == "en"
    assert resolve_teaching_language(subject_code="ENG", user_language="ne") == "en"


def test_nepali_and_social_force_nepali():
    assert teaching_language_for_subject_code("NEP") == "ne"
    assert teaching_language_for_subject_code("SOC") == "ne"
    assert resolve_teaching_language(subject_code="NEP", user_language="en") == "ne"
    assert resolve_teaching_language(subject_code="SOC", user_language="en") == "ne"


def test_computer_and_economics_follow_selected_language():
    assert teaching_language_for_subject_code("COMP") is None
    assert teaching_language_for_subject_code("ECON") is None
    assert resolve_teaching_language(subject_code="COMP", user_language="en") == "en"
    assert resolve_teaching_language(subject_code="COMP", user_language="ne") == "ne"
    assert resolve_teaching_language(subject_code="ECON", user_language="en") == "en"
    assert resolve_teaching_language(subject_code="ECON", user_language="ne") == "ne"


def test_explicit_english_request_overrides_econ_lock():
    assert resolve_teaching_language(
        subject_code="ECON",
        user_language="ne",
        message="in english please",
    ) == "en"
    assert resolve_teaching_language(
        subject_code="ECON",
        user_language="en",
        message="why is it use for",
        recent_student_messages=["give answer in english for economic subject"],
    ) == "en"


def test_other_subjects_follow_user_preference():
    assert teaching_language_for_subject_code("SCI") is None
    assert resolve_teaching_language(subject_code="SCI", user_language="ne") == "ne"
    assert resolve_teaching_language(subject_code="SCI", user_language="en") == "en"
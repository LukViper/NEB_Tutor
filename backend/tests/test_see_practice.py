"""SEE question-bank grids drive practice mix and templates."""

from app.schemas.common import AssessmentConfig
from app.services.see_question_bank import (
    grid_summary,
    is_repeat,
    match_templates,
    paper_code,
    practice_config_for,
    topic_weight,
    vary_template,
)


def test_paper_codes():
    assert paper_code("SCI") == "SCI"
    assert paper_code("SCI-SAMPLE") == "SCI"
    assert paper_code("OPTMATH") == "OPTMATH"
    assert paper_code("MATH") == "MATH"
    assert paper_code("COMP") == "COMP"


def test_science_practice_uses_see_item_sizes():
    cfg = practice_config_for("SCI", "Heredity")
    assert cfg.easy == 2 and cfg.marks_easy == 1
    assert cfg.medium == 2 and cfg.marks_medium == 2
    assert cfg.hard == 1 and cfg.marks_hard == 4


def test_social_and_computer_marks():
    soc = practice_config_for("SOC", "Civic Life")
    assert soc.marks_medium == 5 and soc.marks_hard == 8
    weight = topic_weight("COMP", "Computer Network and Communication")
    assert weight and weight["marks"] == 11
    math_w = topic_weight("MATH", "Compound Interest")
    assert math_w and math_w["marks"] == 13


def test_opt_out_of_see_grid():
    custom = AssessmentConfig(easy=1, medium=2, hard=3, use_see_grid=False)
    cfg = practice_config_for("SCI", "Heat", base=custom)
    assert cfg.hard == 3


def test_grid_summary_mentions_groups():
    text = grid_summary("SCI", "Honey Bee")
    assert "Group A" in text and "75" in text


def test_heredity_templates_from_pdf():
    templates = match_templates("Heredity")
    assert templates
    joined = " ".join(t["stem"].lower() for t in templates)
    assert "mendel" in joined or "punnett" in joined or "sex" in joined or "genetics" in joined
    assert any(t["marks"] >= 2 for t in templates)


def test_vary_and_repeat():
    stem = "A television has a marked price of Rs 40000. Find the bill."
    varied = vary_template(stem, salt=4)
    assert varied != stem
    assert is_repeat(stem, [stem])
    assert not is_repeat("Define pressure and give its SI unit.", [stem])

from pathlib import Path

import pytest
from atlas.agent.guard import classify, is_out_of_scope
from atlas.config.loader import load_all

CFG = load_all(Path(__file__).parents[2] / "config")


def verdict(question, mentioned=None, in_conversation=False):
    v = classify(question, mentioned or {}, CFG.taxonomy, CFG.glossary, in_conversation)
    return v.kind, v.term


@pytest.mark.parametrize(
    "question",
    [
        "Which integrations call the logs API but have no retry logic?",
        "What are the coverage gaps for SIEM?",
        "Which licence does incident response need?",
        "How do platforms map the user id field?",
        "Which SOAR apps can isolate a host?",
    ],
)
def test_questions_about_integrations_go_to_the_agent(question):
    assert verdict(question) == ("on_topic", None)


def test_a_question_naming_a_product_goes_to_the_agent():
    assert verdict("Is Acme any good?", {"product": ["Acme"]}) == ("on_topic", None)


@pytest.mark.parametrize(
    "question",
    [
        "What is the capital of France?",
        "Tell me a joke",
        "Who won the football world cup?",
        "How do I bake bread?",
    ],
)
def test_other_questions_are_off_topic(question):
    assert verdict(question) == ("off_topic", None)


@pytest.mark.parametrize(
    ("question", "term"),
    [
        ("What is SOAR?", "SOAR"),
        ("what's a SIEM", "SIEM"),
        ("Define ECS.", "ECS"),
        ("What does NFR stand for?", "NFR"),
        ("What are use cases?", "Use case"),
        ("Explain the priority score", "Priority"),
    ],
)
def test_a_glossary_term_is_a_definition(question, term):
    assert verdict(question) == ("definition", term)


def test_a_category_term_is_still_a_definition():
    assert verdict("What is SOAR?", {"category": ["SOAR"]}) == ("definition", "SOAR")


def test_a_definition_about_a_named_product_goes_to_the_agent():
    assert verdict("What is a SOAR?", {"product": ["Acme"]})[0] == "on_topic"


def test_a_short_follow_up_stays_in_the_conversation():
    assert verdict("And the second one?", in_conversation=True) == ("on_topic", None)
    assert verdict("And the second one?") == ("off_topic", None)


def test_the_model_marker_is_recognised():
    assert is_out_of_scope("OUT_OF_SCOPE") and is_out_of_scope(" `OUT_OF_SCOPE`.")
    assert not is_out_of_scope("There are 3 [Q1].")

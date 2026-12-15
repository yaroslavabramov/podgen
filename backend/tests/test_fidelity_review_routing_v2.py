import pymorphy3
import pytest

from podgen.audio.fidelity.routing import RULE, RULE_V1, RULE_V2, route


def tokens(text):
    return [dict(text=word, normalized=word.casefold().replace("ё", "е")) for word in text.split()]


def candidate(expected, heard):
    return dict(kind="script_discrepancy", expected_tokens=tokens(expected), recognized_tokens=tokens(heard))


MORPH = pymorphy3.MorphAnalyzer(lang="ru")


@pytest.mark.parametrize(
    ("expected", "heard"),
    [
        ("сорок первого", "41 го"),
        ("тридцатых", "30 х"),
        ("двадцать девятый", "29 й"),
        ("трёх сорока пяти", "3:45"),
        ("Penicillium", "пенициллиум"),
        ("Пеории", "Пиории"),
        ("Александер", "Александр"),
        ("Харолда", "Харольда"),
        ("Хэр", "Херр"),
        ("леченые", "леченные"),
        ("о шип розы", "ашипрозы"),
    ],
)
def test_same_words_written_differently_are_recognizer_variants(expected, heard):
    assert route(candidate(expected, heard), MORPH, RULE, {}) == "recognition_variant"
    assert route(candidate(expected, heard), MORPH, RULE_V1, {}) == "user_confirmation"


@pytest.mark.parametrize(
    ("expected", "heard"),
    [
        ("мышиный", "машинный"),
        ("золотисто", "желтовато"),
        ("инженерия", "инженеры"),
        ("колет", "колят"),
        ("Уильяма Данна", "Улима Дана"),
        ("Дали", "Далее"),
        ("сорок второго", "42 года"),
        ("засчитано", "зачитано"),
    ],
)
def test_different_words_still_reach_the_user(expected, heard):
    assert route(candidate(expected, heard), MORPH, RULE, {}) == "user_confirmation"


@pytest.mark.parametrize("latin,russian", [("Oxford", "Оксфорд"), ("Penicillium", "пенициллиум")])
def test_transliterations_match_in_both_directions(latin, russian):
    for a, b in [(latin, russian), (russian, latin)]:
        assert route(candidate(a, b), MORPH) == "recognition_variant"


def test_unrelated_places_require_review_in_both_directions_and_old_versions_replay():
    for a, b in [("Oxford", "Лондон"), ("Лондон", "Oxford")]:
        difference = candidate(a, b)
        assert route(difference, MORPH) == "user_confirmation"
        assert route(difference, MORPH, RULE_V2) == "recognition_variant"
        expected_v1 = "recognition_variant" if a == "Лондон" else "user_confirmation"
        assert route(difference, MORPH, RULE_V1) == expected_v1

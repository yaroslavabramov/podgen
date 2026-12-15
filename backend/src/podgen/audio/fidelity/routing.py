"""Who handles each script discrepancy: automatic repair, the user, or nobody.

- automatic_repair: the recording adds or omits at least three words of content.
- recognition_variant: the recognizer wrote the same words differently, either in
  another inflection of the same lemma (pymorphy3) or a name in another script.
  Rule /2 adds: a number the script spells and the recognizer wrote in digits with
  a case ending; words that sound the same under a coarse Russian phonetic key,
  including differences of word boundaries; and a capitalized name heard one sound off.
  Rule /3 requires a matching transliteration for each word written in another script.
- user_confirmation: everything else; a person decides from the clip.
"""

import re

import pymorphy3

from .numbers import forms
from .transliteration import matches

RULE_V1 = "fidelity-review-routing/1"
RULE_V2 = "fidelity-review-routing/2"
RULE = "fidelity-review-routing/3"
ENGLISH_RULE = "fidelity-review-routing-en/1"


def rule_for(language):
    return ENGLISH_RULE if language == "en" else RULE


CONTENT_WORDS = 3
CYRILLIC, LATIN = re.compile(r"^[а-яё]+$"), re.compile(r"^[a-z]+$")
DIGITS = re.compile(r"^\d{1,9}$")
CLOCK = re.compile(r"^(\d{1,2}):(\d{2})$")
# Case endings a recognizer appends to digits: "41 го", "30 х", "29 й", "33 м", "30 е".
ENDING = re.compile(r"^[а-я]{1,3}$")
NAME_LENGTH = 6
VOWELS = {"а": "a", "о": "a", "я": "a", "е": "i", "и": "i", "э": "i", "й": "i", "ы": "y", "у": "u", "ю": "u"}
VOICED = {"б": "п", "в": "ф", "г": "к", "д": "т", "ж": "ш", "з": "с"}
LATIN_SOUNDS = dict(
    a="а",
    b="б",
    c="к",
    d="д",
    e="е",
    f="ф",
    g="г",
    h="х",
    i="и",
    j="дж",
    k="к",
    l="л",
    m="м",
    n="н",
    o="о",
    p="п",
    q="к",
    r="р",
    s="с",
    t="т",
    u="у",
    v="в",
    w="в",
    x="кс",
    y="и",
    z="з",
)


def key(word):
    """Coarse sound of a word: vowel classes, no signs, no doubled letters, final devoicing."""
    word = "".join(LATIN_SOUNDS.get(char, char) for char in word.casefold().replace("ё", "е"))
    word = word.replace("ь", "").replace("ъ", "")
    sounds = [VOWELS.get(char, char) for char in word]
    # Doubled consonants sound single; repeated vowels are separate syllables.
    collapsed = [s for i, s in enumerate(sounds) if i == 0 or s != sounds[i - 1] or s in "aiyu"]
    if collapsed and collapsed[-1] in VOICED:
        collapsed[-1] = VOICED[collapsed[-1]]
    return "".join(collapsed)


def one_edit(a, b):
    if a == b or abs(len(a) - len(b)) > 1:
        return a == b
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) == 1
    shorter, longer = sorted((a, b), key=len)
    return any(longer[:i] + longer[i + 1 :] == shorter for i in range(len(longer)))


def spelled_number(expected, heard, known):
    """The script spells numbers that the recognizer wrote as digits, each with an optional ending."""
    values, index = [], 0
    while index < len(heard):
        clock = CLOCK.match(heard[index])
        if clock:  # "3:45" for "трёх сорока пяти"
            values.extend(int(part) for part in clock.groups())
        elif DIGITS.match(heard[index]):
            values.append(int(heard[index]))
        else:
            return False
        index += 1
        if index < len(heard) and ENDING.match(heard[index]):
            index += 1
    if not values or not all(CYRILLIC.match(word) for word in expected):
        return False

    def split(words, rest):
        if not rest:
            return not words
        value = rest[0]
        if value not in known:
            known[value] = forms(value)
        return any(
            words[:size] in known[value] and split(words[size:], rest[1:])
            for size in range(1, len(words) + 1)
        )

    return split(tuple(expected), values)


def route(candidate, morph, rule=RULE, known=None):
    if candidate["kind"] != "script_discrepancy":
        return "user_confirmation"
    expected = [token["normalized"] for token in candidate["expected_tokens"]]
    heard = [token["normalized"] for token in candidate["recognized_tokens"]]
    if abs(len(heard) - len(expected)) >= CONTENT_WORDS:
        return "automatic_repair"
    if rule == ENGLISH_RULE:
        return "user_confirmation"
    if expected and heard:
        for latin, russian, legacy_match in (
            (heard, expected, True),
            (expected, heard, rule == RULE_V2),
        ):
            if all(LATIN.fullmatch(w) for w in latin) and all(CYRILLIC.fullmatch(w) for w in russian):
                if rule in (RULE_V1, RULE_V2):
                    equivalent = legacy_match
                else:
                    equivalent = len(latin) == len(russian) and all(
                        matches(a, b) for a, b in zip(latin, russian, strict=True)
                    )
                return "recognition_variant" if equivalent else "user_confirmation"
    if (
        expected
        and len(expected) == len(heard)
        and all(
            {p.normal_form for p in morph.parse(a)} & {p.normal_form for p in morph.parse(b)}
            for a, b in zip(expected, heard, strict=True)
        )
    ):
        return "recognition_variant"
    if rule == RULE_V1 or not expected or not heard:
        return "user_confirmation"
    if spelled_number(expected, heard, {} if known is None else known):
        return "recognition_variant"
    if key("".join(expected)) == key("".join(heard)):
        return "recognition_variant"
    names = [token["text"] for token in candidate["expected_tokens"]]
    if (
        len(expected) == len(heard) == 1
        and names[0][:1].isupper()
        and len(expected[0]) >= NAME_LENGTH
        and one_edit(key(expected[0]), key(heard[0]))
    ):
        return "recognition_variant"
    return "user_confirmation"


def assign(candidates, rule=RULE):
    morph, known = (None if rule == ENGLISH_RULE else pymorphy3.MorphAnalyzer(lang="ru")), {}
    for candidate in candidates:
        candidate["review_route"] = route(candidate, morph, rule, known)

import random
import re
import time

from podgen.sources.acquisition.representation import paragraph_spans

OLD = re.compile(r"\S(?:.*?\S)?(?=\n\s*\n|$)", re.DOTALL)


def test_spans_equal_the_previous_pattern_on_random_texts():
    rng = random.Random(7)
    for _ in range(20000):
        text = "".join(rng.choice("ab \n\t") for _ in range(rng.randint(0, 40)))
        assert paragraph_spans(text) == [(m.start(), m.end()) for m in OLD.finditer(text)]


def test_a_book_without_blank_lines_is_split_in_linear_time():
    text = (" ".join(["word"] * 12) + "\n") * 40000
    started = time.perf_counter()
    assert paragraph_spans(text) == [(0, len(text) - 1)]
    assert time.perf_counter() - started < 1

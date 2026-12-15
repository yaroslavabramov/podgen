from podgen.web.content import candidate_script_spans


def test_insertion_uses_next_script_token_boundary_and_eof_uses_last_token_end():
    tokens = [
        dict(utterance_id="a", char_start=0, char_end=5),
        dict(utterance_id="b", char_start=6, char_end=12),
    ]
    candidate = dict(operation="insert", script_selectors=[], expected_token_range=[1, 1])
    assert candidate_script_spans(candidate, tokens) == [dict(utterance_id="b", char_start=6, char_end=6)]
    candidate["expected_token_range"] = [2, 2]
    assert candidate_script_spans(candidate, tokens) == [dict(utterance_id="b", char_start=12, char_end=12)]
    assert candidate_script_spans(candidate, []) == []

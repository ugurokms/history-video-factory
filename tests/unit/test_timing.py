"""Narration timing estimation and sentence splitting."""

from __future__ import annotations

import pytest

from tarih_video_factory.domain.timing import (
    CLAUSE_PAUSE_MS,
    PARAGRAPH_PAUSE_MS,
    SENTENCE_PAUSE_MS,
    estimate_duration_ms,
    split_sentences,
    word_count,
)


def test_word_count_handles_turkish_and_apostrophes():
    assert word_count("Almanya'nın küçük kasabalarında") == 3
    assert word_count("1517 yılında") == 2
    assert word_count("") == 0


def test_word_count_ignores_pause_markers():
    assert word_count("bir [[pause:2]] iki") == 2


def test_duration_scales_with_words():
    ten = estimate_duration_ms(" ".join(["kelime"] * 10), words_per_minute=120)
    twenty = estimate_duration_ms(" ".join(["kelime"] * 20), words_per_minute=120)
    assert twenty > ten
    # 10 words at 120 wpm is 5 seconds, with no punctuation to add pauses.
    assert ten == 5000


def test_sentence_terminator_adds_a_pause():
    plain = estimate_duration_ms("bir iki üç", words_per_minute=120)
    stopped = estimate_duration_ms("bir iki üç.", words_per_minute=120)
    assert stopped - plain == SENTENCE_PAUSE_MS


def test_clause_separator_adds_a_shorter_pause():
    plain = estimate_duration_ms("bir iki üç", words_per_minute=120)
    clause = estimate_duration_ms("bir, iki üç", words_per_minute=120)
    assert clause - plain == CLAUSE_PAUSE_MS


def test_paragraph_boundary_adds_a_pause():
    inline = estimate_duration_ms("bir iki", words_per_minute=120)
    ending = estimate_duration_ms("bir iki", words_per_minute=120, ends_paragraph=True)
    assert ending - inline == PARAGRAPH_PAUSE_MS


def test_explicit_pause_marker_is_honoured():
    without = estimate_duration_ms("bir iki", words_per_minute=120)
    with_marker = estimate_duration_ms("bir [[pause:1.5]] iki", words_per_minute=120)
    assert with_marker - without == 1500


def test_duration_has_a_floor():
    assert estimate_duration_ms("a", words_per_minute=400) >= 200


def test_duration_is_deterministic():
    text = "Reform 1517'de başladı; tartışma yüzyıllarca sürdü."
    assert estimate_duration_ms(text, words_per_minute=135) == estimate_duration_ms(
        text, words_per_minute=135
    )


def test_invalid_wpm_rejected():
    with pytest.raises(ValueError, match="words_per_minute"):
        estimate_duration_ms("bir", words_per_minute=0)


def test_split_sentences_returns_offsets_into_the_source():
    text = "Birinci cümle. İkinci cümle! Üçüncü cümle?"
    pieces = split_sentences(text)
    assert [p[0] for p in pieces] == ["Birinci cümle.", "İkinci cümle!", "Üçüncü cümle?"]
    for sentence, start, end in pieces:
        assert text[start:end].strip() == sentence


def test_split_sentences_applies_an_offset():
    text = "Bir cümle. İki cümle."
    pieces = split_sentences(text, offset=100)
    assert pieces[0][1] == 100
    assert pieces[1][1] > 100


def test_split_does_not_break_on_ordinal_numbers():
    # "1517. yılında" is an ordinal, not a sentence end: the next word is lowercase.
    text = "Olay 1517. yılında geçti."
    assert len(split_sentences(text)) == 1


def test_split_handles_empty_and_blank_text():
    assert split_sentences("") == []
    assert split_sentences("   \n  ") == []


def test_split_keeps_a_single_sentence_whole():
    text = "Tek bir cümle var burada"
    assert [p[0] for p in split_sentences(text)] == [text]

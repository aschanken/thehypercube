from pathlib import Path

from wordtally import count_words, top_words

SAMPLE = (Path(__file__).parent / "sample.txt").read_text()


def test_stopwords_left_out() -> None:
    counts = count_words(SAMPLE)
    assert "the" not in counts and "and" not in counts
    assert counts["harbour"] == 3


def test_keep_stopwords() -> None:
    assert count_words("the cat and the hat", keep_stopwords=True)["the"] == 2


def test_top_words() -> None:
    assert top_words(SAMPLE, 2) == [("harbour", 3), ("wall", 2)]


def test_ties_alphabetical() -> None:
    assert top_words("z x y z x y", 3) == [("x", 2), ("y", 2), ("z", 2)]


def test_apostrophes() -> None:
    assert count_words("don't stop; don't")["don't"] == 2

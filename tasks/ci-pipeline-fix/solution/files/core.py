import re
from collections import Counter
from importlib import resources
from pathlib import Path

WORD = re.compile(r"[a-z]+(?:'[a-z]+)?")


def find_stopwords() -> Path | None:
    """The stopword list shipped inside the package, if it is there."""
    p = resources.files("wordtally") / "data" / "stopwords.txt"
    return Path(str(p)) if p.is_file() else None


def stopwords() -> set[str]:
    path = find_stopwords()
    if path is None:
        # A wheel built without its data files would otherwise count every "the" and "and".
        raise RuntimeError("wordtally's stopword list is missing from the installed package")
    return set(path.read_text().split())


def count_words(text: str, *, keep_stopwords: bool = False) -> dict[str, int]:
    skip = set() if keep_stopwords else stopwords()
    counts: dict[str, int] = {}
    for w in WORD.findall(text.lower()):
        if w not in skip:
            counts[w] = counts.get(w, 0) + 1
    return counts


def top_words(text: str, n: int = 10, *, keep_stopwords: bool = False) -> list[tuple[str, int]]:
    """The n most common words, most common first; ties in alphabetical order."""
    counts = Counter(count_words(text, keep_stopwords=keep_stopwords))
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:n]

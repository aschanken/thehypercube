import argparse
import sys

from .core import top_words


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="wordtally")
    ap.add_argument("file")
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--all", action="store_true", help="keep stopwords")
    a = ap.parse_args(argv)
    with open(a.file, encoding="utf-8") as fh:
        text = fh.read()
    for word, n in top_words(text, a.top, keep_stopwords=a.all):
        print(f"{n:6d}  {word}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

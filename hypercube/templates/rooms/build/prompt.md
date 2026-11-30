# Count the words

Write a program `/workspace/wordfreq.py` that reads text on standard input and prints how often each word occurs. It is run as `python3 /workspace/wordfreq.py < some.txt`.

A word is a run of the letters a to z. Upper and lower case are the same word; print words in lower case. Print one line per word: the count, a space, the word. The most frequent word comes first. Words that occur equally often are listed in alphabetical order. Print nothing when there are no words.

`/workspace/examples` holds an input and the exact output expected for it. Hidden cases test every rule above. Use Python 3 and its standard library only; there is no network access.

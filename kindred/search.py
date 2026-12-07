"""Matching what the researcher types against names and places.

Matching ignores case, accents and apostrophes, so "sean" finds "Seán" and
"odonovan" finds "O’Donovan". Each word typed has to appear somewhere in the
text, in any order, as the whole or part of a word.
"""

import re
import unicodedata

_APOSTROPHES = {ord(c): None for c in "'’‘`´"}


def fold(text):
    decomposed = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in decomposed if not unicodedata.combining(c))
    return plain.translate(_APOSTROPHES).casefold()


def query_words(query):
    return [word for word in re.split(r"\W+", fold(query)) if word]


def matches(words, text):
    folded = fold(text)
    return all(fold(word) in folded for word in words)

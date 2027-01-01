#!/usr/bin/env python3
"""Recognise person names in scraped text. Shared by the harvest scripts.

Handles accents, inner capitals (McDonald), particles (van Ryn) and suffixes
(Jr, MBA), and rejects headings or job titles that merely look like names.
"""

from __future__ import annotations

import re

PARTICLES = frozenset(
    "al bin da de del della den der di dos du el la le ten ter van von".split()
)
SUFFIXES = frozenset("jr sr ii iii iv phd md mba cpa esq pmp".split())
NOT_NAME_WORDS = frozenset(
    """
    about academic account advocate alliance alliances analyst announces appoints
    associate board business campus career careers ceo cfo chair chairman chief cofounder
    company contact coo corporate cto customer developer director directors engineer
    engineering evp executive founder general global head hires human joins lead
    leadership learn linkedin manager managing marketing meet more names new news
    officer operations our partner partners partnership partnerships people president
    press principal product program promotes read recruiter recruiting recruitment
    relations resources sales scientist senior software solutions specialist staff
    strategic talent team the university vice vp svp
    co corp group inc labs llc ltd platforms technologies telecom
    """.split()
)
_WORD = re.compile(r"[^\W\d_][^\W\d_'’.\-]*(?:['’.\-][^\W\d_]*)*")
_SEPARATOR = re.compile(r"\s*,\s*|\s+-\s+|\s*[–—|]\s*|:\s+")
MAX_WORDS = 5


def _clean(word: str) -> str:
    return word.strip(".,").lower()


def _is_name_word(word: str) -> bool:
    if not _WORD.fullmatch(word) or not word[0].isupper():
        return False
    if _clean(word) in NOT_NAME_WORDS:
        return False
    letters = [c for c in word if c.isalpha()]
    return len(letters) < 3 or not all(c.isupper() for c in letters)  # IBM, NASA


def parse_person_name(text: str) -> tuple[str, str, str] | None:
    """Return (first, last, full) when the whole text is a person's name."""
    words = re.sub(r"\([^)]*\)", " ", text).split()
    while words and _clean(words[-1]) in SUFFIXES:
        words.pop()
    if not 2 <= len(words) <= MAX_WORDS:
        return None
    if not _is_name_word(words[0]) or not _is_name_word(words[-1]):
        return None
    if not all(_is_name_word(w) or w.lower() in PARTICLES for w in words[1:-1]):
        return None
    last_at = len(words) - 1
    while last_at > 1 and words[last_at - 1].lower() in PARTICLES:
        last_at -= 1
    return words[0], " ".join(words[last_at:]), " ".join(words)


def trailing_name(text: str) -> tuple[str, str, str] | None:
    """Return the person name that ends the text, if there is one."""
    words = text.split()
    start = end = len(words)
    while start and _clean(words[start - 1]) in SUFFIXES:
        start -= 1
    while start and end - start < MAX_WORDS:
        word = words[start - 1]
        if not _is_name_word(word) and word not in PARTICLES:
            break
        start -= 1
    while start < end and words[start] in PARTICLES:
        start += 1
    return parse_person_name(" ".join(words[start:end]))


def find_name_title_pairs(text: str) -> list[tuple[tuple[str, str, str], str]]:
    """Find "Jane Doe, Director of X" style pairs; the title is not validated."""
    pairs = []
    for m in _SEPARATOR.finditer(text):
        name = trailing_name(text[max(0, m.start() - 100) : m.start()])
        if not name:
            continue
        rest = re.split(r"[.\n|]|\s+[-–—]\s+", text[m.end() : m.end() + 101], maxsplit=1)
        title = rest[0][:100].strip(" ,;|-")
        if len(title) >= 3:
            pairs.append((name, title))
    return pairs

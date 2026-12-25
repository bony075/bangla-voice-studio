"""Split long scripts at natural boundaries so every chunk is spoken completely."""
from __future__ import annotations

import re
from dataclasses import dataclass

END = "।?!.…"


@dataclass
class Chunk:
    text: str
    pause: str  # boundary after the chunk: "sentence", "clause", "paragraph" or "end"


def _sentences(par: str) -> list[str]:
    # A sentence ends at । ? ! or a full stop that follows a letter, plus closing quotes.
    parts = re.findall(r".+?(?:[।?!…]+|(?<=[^\s.])\.+)[\"')]*(?=\s|$)|.+$", par, flags=re.S)
    return [p.strip() for p in parts if p.strip()]


def _split_long(s: str, limit: int) -> list[str]:
    """Break an over-long sentence at commas, then before conjunctions, then at spaces. Never inside a word."""
    if len(s) <= limit:
        return [s]
    window = s[:limit + 1]
    floor = limit // 3
    cut = max((m.end() for m in re.finditer(r"[,;:-](?=\s)", window) if m.end() >= floor), default=0)
    if not cut:
        cut = max((m.start() for m in re.finditer(r"\s(?=(?:এবং|কিন্তু|অথবা|কারণ|তাই|যদি|তবে|আর|যে|বা)\s)", window) if m.start() >= floor), default=0)
    if not cut:
        cut = window.rfind(" ")
    if cut <= 0:  # one enormous token: keep it whole rather than corrupt a conjunct
        nxt = s.find(" ")
        if nxt < 0:
            return [s]
        cut = nxt
    return [s[:cut].strip()] + _split_long(s[cut:].strip(), limit)


def split(text: str, max_chars: int = 160, min_chars: int = 25) -> list[Chunk]:
    """Very short sentences are joined to a neighbour: cloning models are least reliable on them."""
    out: list[Chunk] = []
    for par in re.split(r"\n+", text):
        units: list[Chunk] = []
        for sent in _sentences(par.strip()):
            pieces = _split_long(sent, max_chars)
            units += [Chunk(p, "clause") for p in pieces[:-1]] + [Chunk(pieces[-1], "sentence")]
        merged: list[Chunk] = []
        for u in units:
            prev = merged[-1] if merged else None
            if prev and (len(prev.text) < min_chars or len(u.text) < min_chars) and len(prev.text) + len(u.text) < max_chars:
                merged[-1] = Chunk(f"{prev.text} {u.text}", u.pause)
            else:
                merged.append(u)
        if merged:
            merged[-1].pause = "paragraph"
            out += merged
    if out:
        out[-1].pause = "end"
    return out

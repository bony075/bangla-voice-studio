"""Automatic checks on generated speech. They catch missing words and wrong voices; they do not replace listening."""
from __future__ import annotations

import re
import unicodedata

from .text.normalize import normalize

CER_GOOD = 0.02    # above this, Maximum Quality makes another take
CER_LISTEN = 0.06  # a finished part above this is worth a listen


def _letters(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    # The recogniser writes no punctuation and is inconsistent about these spellings of one sound (ষোল/ষোলো, ভাল/ভালো).
    s = re.sub(r"(?<=[\u0980-\u09ff])ো(?![\u0980-\u09ff])", "", s)
    s = re.sub(r"[^\u0980-\u09ff]", "", s).replace("।", "").replace("ঁ", "")
    return s.translate(str.maketrans({"ী": "ি", "ূ": "ু", "ঈ": "ই", "ঊ": "উ", "ণ": "ন", "ষ": "শ"}))


def edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[-1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def cer(expected: str, heard: str) -> float:
    """Character error rate between the script and what a speech recogniser heard."""
    e, h = _letters(normalize(expected).text), _letters(normalize(heard).text)
    return round(edit_distance(h, e) / max(1, len(e)), 4) if e else 0.0


def take_score(metrics: dict) -> float:
    """Lower is better. Words first, voice second."""
    s = metrics.get("cer", 1.0) + (1.0 if metrics.get("truncated") else 0.0)
    return s + 0.3 * (1 - metrics["similarity"]) if metrics.get("similarity") is not None else s


def acceptable(metrics: dict) -> bool:
    return not metrics.get("truncated") and metrics.get("cer", 1.0) <= CER_GOOD

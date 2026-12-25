"""SubRip parsing."""
from __future__ import annotations

import re

_TIME = r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"


def parse(text: str) -> list[tuple[float, float, str]]:
    """Return (start, end, line) tuples. Raises ValueError with the cue number when something is wrong."""
    cues = []
    for i, block in enumerate(re.split(r"\n\s*\n", text.replace("\ufeff", "").replace("\r\n", "\n").strip()), 1):
        if not block.strip():
            continue
        m = re.search(_TIME + r"\s*-->\s*" + _TIME, block)
        if not m:
            raise ValueError(f"Subtitle {i} has no valid time line.")
        g = [int(x.ljust(3, "0")) if k in (3, 7) else int(x) for k, x in enumerate(m.groups())]
        start, end = (h * 3600 + mi * 60 + s + ms / 1000 for h, mi, s, ms in (g[:4], g[4:]))
        if end <= start:
            raise ValueError(f"Subtitle {i} ends before it starts.")
        line = " ".join(re.sub(r"<[^>]+>|\{\\[^}]*\}", "", block[m.end():]).split())
        if line:
            cues.append((start, end, line))
    if not cues:
        raise ValueError("No subtitles found.")
    return sorted(cues, key=lambda c: c[0])

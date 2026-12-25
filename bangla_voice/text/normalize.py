"""Turn written Bengali into the words a speaker would say.

`normalize()` returns the new text, a list of every change, and warnings about anything it
could not read confidently, so the user can review the result before generating audio.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from . import lexicon as lx
from .numbers import BN2EN, ONES, ORDINALS, cardinal, day_of_month, number, year

D = r"[0-9০-৯]"
NUM = rf"{D}+(?:,{D}+)*(?:\.{D}+)?"
NOT_DIGIT_BEFORE = r"(?<![0-9০-৯.,])"
BN = r"\u0980-\u09FF"


@dataclass
class Result:
    text: str
    changes: list = field(default_factory=list)   # [(original, spoken), ...]
    warnings: list = field(default_factory=list)


def clean_unicode(text: str) -> str:
    """NFC (composes ো/ৌ, decomposes ড়/ঢ়/য় to the form the tokenizers expect) and tidy invisible characters."""
    text = unicodedata.normalize("NFC", text)
    text = re.sub("[\ufeff\u200b\u2060\u00ad]", "", text).replace("\u00a0", " ")
    # ZWJ matters only in র‍্য; ZWNJ only splits conjuncts. Elsewhere they are typing residue.
    text = re.sub("(?<!র)\u200d", "", text)
    text = text.replace("\u200c", "")
    text = text.replace("|", "।").replace("॥", "।")
    return text.translate(str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'", "…": "...", "–": "-", "—": "-"}))


def _ascii(s: str) -> str:
    return s.translate(BN2EN).replace(",", "")


def _time_words(h: int, m: int, locative: bool) -> str:
    h12 = h % 12 or 12
    if m == 0:
        return ONES[h12] + ("টায়" if locative else "টা")
    return f"{ONES[h12]}টা {ONES[m]} " + ("মিনিটে" if locative else "মিনিট")


def _part_of_day(h: int) -> str:
    for limit, name in ((4, "রাত"), (6, "ভোর"), (12, "সকাল"), (15, "দুপুর"), (18, "বিকাল"), (20, "সন্ধ্যা"), (24, "রাত")):
        if h < limit:
            return name
    return ""


class _Normalizer:
    def __init__(self, dictionary, english, banglish):
        self.dictionary = {clean_unicode(k): v for k, v in (dictionary or {}).items() if k.strip()}
        self.english, self.banglish = english, banglish
        self.changes, self.warnings, self.held = [], [], []

    def hold(self, original, spoken):
        """Record a change and protect the result from later rules with a private-use placeholder."""
        if original.strip() != spoken.strip():
            self.changes.append((original.strip(), spoken.strip()))
        self.held.append(spoken)
        return chr(0xE000 + len(self.held) - 1)

    def sub(self, pattern, fn, text, flags=0):
        def run(m):
            spoken = fn(m)
            return m.group(0) if spoken is None else self.hold(m.group(0), spoken)
        return re.sub(pattern, run, text, flags=flags)

    def run(self, text):
        t = clean_unicode(text)
        for term in sorted(self.dictionary, key=len, reverse=True):
            latin = re.escape(term)
            pat = rf"(?<![A-Za-z]){latin}(?![A-Za-z])" if re.search("[A-Za-z]", term) else rf"(?<![{BN}]){latin}"
            t = self.sub(pat, lambda m, v=self.dictionary[term]: v, t, re.I)
        t = self.sub(r"https?://\S+|www\.\S+|\S+@\S+\.\w+", self._address, t)
        for k in sorted(lx.ABBREVIATIONS, key=len, reverse=True):
            # 'লি.' after a number is litres, handled with the units.
            pat = rf"(?<![{BN}A-Za-z0-9.]){re.escape(k)}(?![{BN}A-Za-z])"
            if k in lx.UNITS:
                pat = rf"(?<!{D})(?<!{D} )" + pat
            t = self.sub(pat, lambda m, v=lx.ABBREVIATIONS[k]: v, t)
        t = self._numbers(t)
        t = self._latin(t)
        while re.search("[\ue000-\uf8ff]", t):
            t = re.sub("[\ue000-\uf8ff]", lambda m: self.held[ord(m.group(0)) - 0xE000], t)
        t = t.replace("&", " এবং ")
        t = re.sub(r"[*_#~`^<>{}\[\]\\]", " ", t)
        t = re.sub(r"\s*\.{3,}\s*", "... ", t)
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r" +([।,;:!?])", r"\1", t)
        t = re.sub(r" ?\n ?", "\n", t)
        self._check_leftovers(t)
        return Result(unicodedata.normalize("NFC", t).strip(), self.changes, self.warnings)

    def _address(self, m):
        self.warnings.append(f"Link or email left as written: {m.group(0)}")
        return m.group(0)

    def _numbers(self, t):
        def date(m):
            d, mo, y = (int(_ascii(x)) for x in m.groups())
            if not (1 <= d <= 31 and 1 <= mo <= 12):
                return None
            return f"{day_of_month(d)} {lx.MONTHS[mo - 1]} {year(y if y > 99 else 2000 + y)}"

        def iso(m):
            y, mo, d = (int(_ascii(x)) for x in m.groups())
            if not (1 <= d <= 31 and 1 <= mo <= 12):
                return None
            return f"{day_of_month(d)} {lx.MONTHS[mo - 1]} {year(y)}"

        t = self.sub(rf"(?<!{D})({D}{{4}})-({D}{{1,2}})-({D}{{1,2}})(?!{D})", iso, t)
        t = self.sub(rf"(?<!{D})({D}{{1,2}})[/.-]({D}{{1,2}})[/.-]({D}{{4}}|{D}{{2}})(?!{D})", date, t)

        def clock(m):
            h, mi = int(_ascii(m["h"])), int(_ascii(m["m"]))
            if h > 23 or mi > 59:
                return None
            ap = (m["ap"] or "").lower().replace(".", "")
            if ap == "pm" and h < 12:
                h += 12
            elif ap == "am" and h == 12:
                h = 0
            words = _time_words(h, mi, bool(m["loc"]))
            return f"{_part_of_day(h)} {words}" if ap or h > 12 or h == 0 else words

        t = self.sub(rf"(?<![0-9০-৯:])(?P<h>{D}{{1,2}}):(?P<m>{D}{{2}})(?!{D}|:)"
                     r"(?:\s*(?P<ap>[AaPp]\.?[Mm]\b\.?))?(?:\s*(?P<loc>টায়|মিনিটে|-?এ(?![\u0980-\u09FF]))|\s*টা(?![\u0980-\u09FF]))?", clock, t)
        t = self.sub(rf"(?<!{D})({D}{{1,2}})\s*([AaPp])\.?[Mm]\b\.?", lambda m: (
            lambda h: f"{_part_of_day(h)} {_time_words(h, 0, False)}" if h < 24 else None)(
            int(_ascii(m[1])) % 12 + (12 if m[2] in "Pp" else 0)), t)

        # Phone numbers: digit by digit, grouped so the voice can breathe.
        def phone(m):
            s = re.sub(r"\D", "", _ascii(m.group(0)))
            lead = "প্লাস " if m.group(0).lstrip().startswith("+") else ""
            cut = [s[:5], s[5:8], s[8:]] if len(s) == 11 else [s[i:i + 4] for i in range(0, len(s), 4)]
            return lead + ", ".join(" ".join(ONES[int(c)] for c in part) for part in cut if part)
        t = self.sub(rf"(?<!{D})(?:\+(?:88|৮৮)[ -]?)?[0০][1১]{D}{{3}}[ -]?{D}{{3}}[ -]?{D}{{3}}(?!{D})", phone, t)

        cur = "|".join(re.escape(k) for k in sorted(lx.CURRENCY, key=len, reverse=True))
        scale = r"(?:\s*(?P<s>হাজার|লাখ|লক্ষ|কোটি|মিলিয়ন|বিলিয়ন))?"
        t = self.sub(rf"(?P<c>{cur})\s*(?P<n>{NUM}){scale}(?:/-)?(?:\s*টাকা)?",
                     lambda m: " ".join(filter(None, (number(_ascii(m["n"])), m["s"], lx.CURRENCY[m["c"]]))), t)
        t = self.sub(rf"{NOT_DIGIT_BEFORE}(?P<n>{NUM})\s*(?P<c>{cur}|/-)(?![A-Za-z])",
                     lambda m: f"{number(_ascii(m['n']))} {lx.CURRENCY.get(m['c'], 'টাকা')}", t)

        rng = rf"{NOT_DIGIT_BEFORE}({NUM})\s*(?:-|~)\s*({NUM})(?=\s*[%{BN}]|\s|[।,.?!]|$)"
        t = self.sub(rng + r"\s*%", lambda m: f"{number(_ascii(m[1]))} থেকে {number(_ascii(m[2]))} শতাংশ", t)
        t = self.sub(rng, lambda m: f"{number(_ascii(m[1]))} থেকে {number(_ascii(m[2]))}", t)
        t = self.sub(rf"{NOT_DIGIT_BEFORE}(-?)({NUM})\s*(?:%|শতাংশ)",
                     lambda m: ("মাইনাস " if m[1] else "") + number(_ascii(m[2])) + " শতাংশ", t)

        units = "|".join(re.escape(k) for k in sorted(lx.UNITS, key=len, reverse=True))
        t = self.sub(rf"{NOT_DIGIT_BEFORE}((?:(?<![\w{BN}])-)?)({NUM})\s*({units})(?![A-Za-z{BN}])",
                     lambda m: ("মাইনাস " if m[1] else "") + f"{number(_ascii(m[2]))} {lx.UNITS[m[3]]}", t)

        def ordinal(m):
            return ORDINALS.get(int(_ascii(m[1])))
        t = self.sub(rf"(?<!{D})({D}{{1,2}})(?:ম|য়|র্থ|ষ্ঠ|তম|শ)(?![{BN}])", ordinal, t)
        t = self.sub(rf"(?<!{D})({D}{{1,2}})(?:লা|রা|ঠা|ই|শে)(?![{BN}])",
                     lambda m: day_of_month(int(_ascii(m[1]))) if 1 <= int(_ascii(m[1])) <= 31 else None, t)
        # A year is only a year when the sentence says so.
        t = self.sub(rf"(?<!{D})({D}{{4}})(?=\s*(?:সাল|খ্রিস্টাব্দ|খ্রি|বঙ্গাব্দ|-?এর\s+(?:{'|'.join(lx.MONTHS)})))",
                     lambda m: year(int(_ascii(m[1]))), t)
        t = self.sub(rf"(?<=(?:{'|'.join(x[-2:] for x in lx.MONTHS)})[ ,])\s*({D}{{4}})(?!{D})",
                     lambda m: " " + year(int(_ascii(m[1]))), t)
        t = self.sub(rf"({D}+)/({D}+)(?!{D})", lambda m: f"{number(_ascii(m[2]))} ভাগের {number(_ascii(m[1]))}", t)
        t = self.sub(rf"(?<![\w{BN}])-({NUM})", lambda m: "মাইনাস " + number(_ascii(m[1])), t)
        return self.sub(NUM, lambda m: number(_ascii(m.group(0))), t)

    def _latin(self, t):
        def word(m):
            w = m.group(0)
            low = w.lower()
            if self.banglish and low in lx.BANGLISH:
                return lx.BANGLISH[low]
            if self.english:
                if low in lx.ENGLISH:
                    return lx.ENGLISH[low]
                if w.isupper() and 2 <= len(w) <= 5:
                    return "".join(lx.LETTERS[c] for c in w)
                if len(w) == 1 and w.isupper():
                    return lx.LETTERS[w]
            note = f"No Bengali reading for '{w}'; add it to the pronunciation dictionary or edit the text."
            if note not in self.warnings:
                self.warnings.append(note)
            return None
        # Keep addresses, which were already held, out of this pass.
        return self.sub(r"[A-Za-z]+(?:'[a-z]+)?", word, t)

    def _check_leftovers(self, t):
        odd = sorted({c for c in t if unicodedata.category(c) in ("So", "Cn", "Co")})
        if odd:
            self.warnings.append("These symbols are not spoken: " + " ".join(odd))


def normalize(text: str, dictionary: dict | None = None, *, english: bool = True, banglish: bool = False) -> Result:
    """Normalise `text`. `dictionary` maps written terms to spoken forms and always wins."""
    if not text or not text.strip():
        return Result("")
    out = Result("")
    lines = []
    # One line at a time keeps the placeholder range from running out on book-length scripts.
    for line in clean_unicode(text).split("\n"):
        r = _Normalizer(dictionary, english, banglish).run(line) if line.strip() else Result("")
        lines.append(r.text)
        out.changes += r.changes
        out.warnings += [w for w in r.warnings if w not in out.warnings]
    out.text = "\n".join(lines).strip()
    return out

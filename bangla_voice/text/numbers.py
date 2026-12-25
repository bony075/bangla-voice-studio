"""Bengali number words (Bangladeshi spelling and lakh/crore grouping)."""
from __future__ import annotations

ONES = """শূন্য এক দুই তিন চার পাঁচ ছয় সাত আট নয় দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোলো সতেরো আঠারো উনিশ
বিশ একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ
চল্লিশ একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ পঞ্চাশ একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন আটান্ন ঊনষাট
ষাট একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর সত্তর একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি
আশি একাশি বিরাশি তিরাশি চুরাশি পঁচাশি ছিয়াশি সাতাশি আটাশি ঊননব্বই নব্বই একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই""".split()
assert len(ONES) == 100

BN2EN = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

ORDINALS = {1: "প্রথম", 2: "দ্বিতীয়", 3: "তৃতীয়", 4: "চতুর্থ", 5: "পঞ্চম", 6: "ষষ্ঠ", 7: "সপ্তম", 8: "অষ্টম", 9: "নবম", 10: "দশম",
            11: "একাদশ", 12: "দ্বাদশ", 13: "ত্রয়োদশ", 14: "চতুর্দশ", 15: "পঞ্চদশ", 16: "ষোড়শ", 17: "সপ্তদশ", 18: "অষ্টাদশ", 19: "ঊনবিংশ", 20: "বিংশ", 21: "একবিংশ"}
_DAY = {1: "পহেলা", 2: "দোসরা", 3: "তেসরা", 4: "চৌঠা"}


def cardinal(n: int) -> str:
    if n < 0:
        return "ঋণাত্মক " + cardinal(-n)
    if n < 100:
        return ONES[n]
    parts = []
    crore, n = divmod(n, 10_000_000)
    if crore:
        parts.append(cardinal(crore) + " কোটি")
    for size, name in ((100_000, "লাখ"), (1000, "হাজার")):
        q, n = divmod(n, size)
        if q:
            parts.append(f"{ONES[q]} {name}")
    q, n = divmod(n, 100)
    if q:
        parts.append(ONES[q] + "শ")
    if n:
        parts.append(ONES[n])
    return " ".join(parts)


def year(n: int) -> str:
    """1971 is read as hundreds, 2026 as thousands."""
    if 1100 <= n <= 1999:
        h, r = divmod(n, 100)
        return ONES[h] + "শ" + (f" {ONES[r]}" if r else "")
    return cardinal(n)


def digits(s: str) -> str:
    return " ".join(ONES[int(c)] for c in s)


def number(s: str) -> str:
    """Read a plain ASCII number string such as '12', '3.14' or '01711'."""
    whole, _, frac = s.partition(".")
    if len(whole) > 1 and whole[0] == "0" and not frac:
        return digits(whole)
    words = cardinal(int(whole or "0"))
    return f"{words} দশমিক {digits(frac)}" if frac else words


def day_of_month(n: int) -> str:
    if n in _DAY:
        return _DAY[n]
    return ONES[n] + ("ই" if n <= 18 else "ে")

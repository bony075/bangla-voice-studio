import random

import pytest

from bangla_voice.text.chunk import split
from bangla_voice.text.normalize import normalize
from bangla_voice.text.numbers import ONES, cardinal, year


@pytest.mark.parametrize("written, spoken", [
    ("২০২৬", "দুই হাজার ছাব্বিশ"), ("৫০০ টাকা", "পাঁচশ টাকা"), ("২৫%", "পঁচিশ শতাংশ"), ("AI", "এআই"), ("ড. রহমান", "ডক্টর রহমান"),
    ("1971 সালে", "উনিশশ একাত্তর সালে"), ("৳১,২৫,০০০", "এক লাখ পঁচিশ হাজার টাকা"), ("১৬/১২/২০২৬", "ষোলোই ডিসেম্বর দুই হাজার ছাব্বিশ"),
    ("2026-12-20", "বিশে ডিসেম্বর দুই হাজার ছাব্বিশ"), ("৩.১৪", "তিন দশমিক এক চার"), ("২১শে ফেব্রুয়ারি", "একুশে ফেব্রুয়ারি"),
    ("৩য় শ্রেণি", "তৃতীয় শ্রেণি"), ("১০:৩০ টায়", "দশটা ত্রিশ মিনিটে"), ("৫টায়", "পাঁচটায়"), ("5 km", "পাঁচ কিলোমিটার"), ("-৫ °C", "মাইনাস পাঁচ ডিগ্রি সেলসিয়াস"),
    ("৫-১০ কেজি", "পাঁচ থেকে দশ কেজি"), ("মূল্য ১৫০/-", "মূল্য একশ পঞ্চাশ টাকা"), ("0", "শূন্য"), ("কোটি ৳2,50,00,000", "কোটি দুই কোটি পঞ্চাশ লাখ টাকা"),
])
def test_reads_as_spoken(written, spoken):
    assert normalize(written).text == spoken.replace("য়", "য়").replace("ড়", "ড়")


def test_words_without_numbers_are_untouched():
    s = "বাংলাদেশের প্রাকৃতিক সৌন্দর্য পৃথিবীর মানুষকে মুগ্ধ করে।"
    r = normalize(s)
    assert r.text == normalize(r.text).text and not r.changes and not r.warnings
    assert len(r.text) == len(s.replace("য়", "য়"))


def test_spec_sentence():
    assert normalize("আমাদের নতুন AI Software বাংলা ভাষায় Voice Cloning করতে সক্ষম।").text.startswith("আমাদের নতুন এআই সফটওয়্যার বাংলা")


def test_dictionary_wins_and_respects_word_starts():
    assert normalize("AI ও BRAC", {"BRAC": "ব্র্যাক", "AI": "কৃত্রিম বুদ্ধিমত্তা"}).text == "কৃত্রিম বুদ্ধিমত্তা ও ব্র্যাক"
    assert normalize("অকাল কাল", {"কাল": "গতকাল"}).text == "অকাল গতকাল"


def test_unknown_english_is_reported_not_guessed():
    r = normalize("Zyzzyva শব্দ")
    assert "Zyzzyva" in r.text and any("Zyzzyva" in w for w in r.warnings)


def test_banglish_only_on_request():
    assert normalize("ami bhalo").text == "ami bhalo"
    assert normalize("ami bhalo", banglish=True).text == "আমি ভালো"


def test_both_unicode_forms_agree():
    assert normalize("হয়").text == normalize("হ\u09df").text
    assert normalize("ক\u200bলম").text == "কলম"


def test_number_table():
    assert len(set(ONES)) == 100
    assert cardinal(1_23_45_678) == "এক কোটি তেইশ লাখ পঁয়তাল্লিশ হাজার ছয়শ আটাত্তর"
    assert year(1971) == "উনিশশ একাত্তর" and year(2000) == "দুই হাজার"


def test_many_replacements_in_one_text():
    r = normalize("\n".join("১২ ১৩ ১৪ ১৫" for _ in range(3000)))
    assert r.text.count("বারো") == 3000


def test_chunks_lose_nothing_and_respect_limit():
    rng = random.Random(1)
    words = "বাংলাদেশ সৌন্দর্য মুগ্ধ করে এবং আমরা বিস্তারিত আলোচনা করব কিন্তু ক্ষুদ্র ব্যবসায়ীরা".split()
    text = "\n\n".join(" ".join(" ".join(rng.choices(words, k=rng.randint(1, 60))) + rng.choice("।?!") for _ in range(5)) for _ in range(6))
    chunks = split(text, 160)
    assert " ".join(c.text for c in chunks).split() == text.split()
    assert max(len(c.text) for c in chunks) <= 160
    assert chunks[-1].pause == "end" and sum(c.pause == "paragraph" for c in chunks) == 5


def test_short_sentences_are_joined():
    assert [c.text for c in split("হ্যাঁ। আমি কালকে অবশ্যই আসব, চিন্তা করবেন না।")] == ["হ্যাঁ। আমি কালকে অবশ্যই আসব, চিন্তা করবেন না।"]


def test_one_giant_word_is_not_cut():
    assert split("ক" * 500, 100)[0].text == "ক" * 500


@pytest.mark.parametrize("text", ["", "   ", "\n\n"])
def test_empty(text):
    assert normalize(text).text == "" and split(text) == []

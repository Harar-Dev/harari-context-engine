"""Tests for the phonology inventory and the Latin->IPA converter.

Inline fixtures only: the inventory must be self-consistent without the
external dictionary, so these tests run anywhere the package runs.
"""
import unittest

from harari_ctx.phonology import (
    CONSONANTS,
    GEMINATION,
    UNRESOLVED_GRAPHEMES,
    VOWEL_LENGTH,
    VOWELS,
    build_report,
    ipa_segments,
    to_ipa,
    unresolved_graphemes,
)
from harari_ctx.translit import KEPT_DISTINCT, VARIANT_GROUPS


#: Every Ethiopic consonant row that occurs in the dataset's Ge'ez fields
#: (from the 31,756 entries).  ``፠`` is a section mark, not a sound.
FIDEL_ROWS = (
    "ሀ ለ ሐ መ ረ ሰ ሸ ቀ በ ተ ኀ ነ አ ከ ኸ ወ ዐ ዘ ዠ የ ደ ጀ ገ ጠ ጨ ጸ ፈ ፐ ቨ ኘ ቸ ጐ ዸ"
).split()


def _fidel_owner():
    owner = {}
    for consonant in CONSONANTS:
        for letter in consonant["fidel"]:
            owner.setdefault(letter, set()).add(consonant["id"])
    return owner


# ---------------------------------------------------------------------------
# Inventory consistency
# ---------------------------------------------------------------------------

def check_ids_are_unique():
    ids = [c["id"] for c in CONSONANTS] + [v["id"] for v in VOWELS]
    assert len(ids) == len(set(ids))


def check_every_fidel_letter_maps_to_one_phoneme():
    conflicts = {letter: owners for letter, owners in _fidel_owner().items() if len(owners) > 1}
    assert conflicts == {}


def check_every_attested_fidel_row_is_covered():
    # The inventory stores full syllables (e.g. ዻ), so reduce them to their row.
    covered = set()
    for consonant in CONSONANTS:
        for letter in consonant["fidel"]:
            covered.add(chr(ord(letter) - (ord(letter) - 0x1200) % 8))
    missing = [row for row in FIDEL_ROWS if row not in covered]
    assert missing == []


def check_velar_fricative_has_both_fidel_rows():
    # The classic ḫ row ኀ is a 3-occurrence variant of ኸ, not a second phoneme.
    x = next(c for c in CONSONANTS if c["id"] == "x")
    assert "ኸ" in x["fidel"] and "ኀ" in x["fidel"]


def check_every_translit_grapheme_is_known():
    members = [m for group in VARIANT_GROUPS for m in group["members"]]
    unresolved = set(unresolved_graphemes())
    unknown = []
    for member in members:
        if member in unresolved:
            unknown.append(member)
            continue
        if any(not seg["resolved"] for seg in ipa_segments(member)):
            unknown.append(member)
    assert unknown == []


def check_every_kept_distinct_contrast_survives_ipa():
    # Each kept contrast must still produce different IPA, otherwise the
    # converter would silently undo a decision translit.py made.
    for group in KEPT_DISTINCT:
        members = [m for m in group["members"] if m.isalpha() or "'" in m or "ʼ" in m]
        pairs = [(a, b) for a in members for b in members if a < b and a.isalpha() and b.isalpha()]
        for a, b in pairs:
            assert to_ipa(a) != to_ipa(b), (group["id"], a, b)


def check_every_consonant_has_ipa_and_three_examples():
    for consonant in CONSONANTS:
        assert consonant["ipa"], consonant["id"]
        assert consonant["confidence"] in {"high", "medium", "low"}
        assert len(consonant["examples"]) >= 3, consonant["id"]
        for ex in consonant["examples"]:
            assert ex["word"] and ex["gloss"], (consonant["id"], ex)


def check_every_consonant_has_a_latin_grapheme_or_a_reason_not_to():
    for consonant in CONSONANTS:
        assert consonant["latin"], consonant["id"]
        if not consonant["fidel"]:
            # No fidel row exists for these; the note must say why.
            assert consonant["notes"], consonant["id"]


def check_low_confidence_entries_explain_themselves():
    for consonant in CONSONANTS:
        if consonant["confidence"] != "high":
            assert consonant["notes"], consonant["id"]


def check_arabic_letters_are_letters():
    for consonant in CONSONANTS:
        for letter in consonant["arabic"]:
            assert letter.isalpha(), (consonant["id"], letter)


def check_vowels_have_short_long_pairs():
    by_id = {v["id"]: v for v in VOWELS}
    for vowel in ("a", "e", "i", "o", "u"):
        assert by_id[vowel]["ipa_long"].endswith("ː")
        assert by_id[vowel]["ipa_long"][:-1] == by_id[vowel]["ipa"]
    assert by_id["ə"]["ipa_long"] is None


def check_vowel_orders_are_within_the_fidel_range():
    for vowel in VOWELS:
        for order in vowel["fidel_orders"]:
            assert 1 <= order <= 7


def check_gemination_has_minimal_pairs():
    assert GEMINATION["phonemic"] is True
    assert len(GEMINATION["minimal_pairs"]) >= 3
    for pair in GEMINATION["minimal_pairs"]:
        assert pair["single"] != pair["geminate"]
        assert "ː" in to_ipa(pair["geminate"])


def check_vowel_length_has_minimal_pairs():
    assert VOWEL_LENGTH["phonemic"] is True
    assert len(VOWEL_LENGTH["minimal_pairs"]) >= 3
    for pair in VOWEL_LENGTH["minimal_pairs"]:
        assert "ː" in to_ipa(pair["long"])


def check_unresolved_graphemes_are_documented():
    for item in UNRESOLVED_GRAPHEMES:
        assert item["grapheme"] and item["reason"]
        assert item["count"] >= 1


# ---------------------------------------------------------------------------
# to_ipa behaviour
# ---------------------------------------------------------------------------

def check_ipa_examples():
    cases = {
        "bāya": "baːja",
        "gār": "gaːr",
        "ḥarar": "ħarar",
        "ṭ": "tʼ",
        "ṣ": "sʼ",
        "č̣ilma": "tʃʼilma",
        "š": "ʃ",
        "č": "tʃ",
        "ñ": "ɲ",
        "ǧ": "dʒ",
        "x": "x",
        "kh": "x",
        "sikha": "sixa",
        "ṣ": "sʼ",
        "dabbal": "dabːal",
        "alla": "alːa",
    }
    for latin, ipa in cases.items():
        assert to_ipa(latin) == ipa, latin


def check_h_and_pharyngeal_h_stay_apart():
    assert to_ipa("baḥ") == "baħ"
    assert to_ipa("bah") == "bah"
    assert to_ipa("baḥ") != to_ipa("bah")


def check_length_is_marked():
    assert to_ipa("ā") == "aː"
    assert to_ipa("a") == "a"
    assert to_ipa("ā") != to_ipa("a")


def check_doubled_vowel_is_not_a_long_vowel():
    # aa spans a morpheme boundary in Harari, so it is not the macron length.
    assert to_ipa("aa") == "a.a"
    assert to_ipa("aa") != to_ipa("ā")


def check_gemination_only_applies_to_consonants():
    assert to_ipa("bb") == "bː"
    assert to_ipa("ee") == "e.e"


def check_unresolved_is_marked_not_dropped():
    assert to_ipa("é") == "⟨é⟩"
    assert to_ipa("ሐ") == "⟨ሐ⟩"
    assert any(not seg["resolved"] for seg in ipa_segments("é"))


def check_mapped_letters_win_over_the_unresolved_list():
    # ŋ and ḍ are in the dataset's unresolved letters but this module decides them.
    assert to_ipa("ŋ") == "ŋ"
    assert to_ipa("ḍ") == "dʼ"


def check_non_latin_passes_through_as_unresolved():
    segs = ipa_segments("በ")
    assert len(segs) == 1 and segs[0]["resolved"] is False


def check_empty_input():
    assert to_ipa("") == ""
    assert ipa_segments("") == []


def check_report_is_serializable():
    report = build_report()
    assert report["consonant_count"] == len(CONSONANTS)
    assert report["vowel_count"] == len(VOWELS)
    import json
    json.dumps(report, ensure_ascii=False)


class TestPhonology(unittest.TestCase):
    """Each check above as a unittest case (pytest collects it too)."""


def _as_case(check):
    def case(self):
        check()
    case.__name__ = check.__name__.replace("check_", "test_", 1)
    return case


for _name, _check in list(globals().items()):
    if _name.startswith("check_") and callable(_check):
        setattr(TestPhonology, _name.replace("check_", "test_", 1), _as_case(_check))

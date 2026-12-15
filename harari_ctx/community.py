"""Intake the shared Harari teaching chat as community evidence.

Why: a group of Harari speakers spent one session teaching a model in a Gemini
chat.  Their statements are useful colloquial evidence, but the same chat also
contains the model's own guesses and summaries.  Mixing the two would quietly
turn model output into "attested" data, so speaker-stated forms and
model-inferred forms are kept in separate lists, and only the speaker-stated
ones are cross-checked against the scholarly grammar reference and the merged
dictionary dataset.

The raw chat is never copied into the repository: only the extracted forms and
short evidence quotes are kept.  This is a chat, not a scholarly source, so
uncertainty is recorded (confidence, conflicts, spelling variants) instead of
being resolved silently.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from .dataset import load_dataset
from .normalize import normalize, strip_diacritics

DEFAULT_GRAMMAR = Path("results/grammar_reference.json")
# Same read-only dataset every other module uses; never written to.
DEFAULT_DATASET = Path(
    "/home/hash/projects/harari/dictionary-engine/data/processed/dataset.slim.json"
)
DEFAULT_FORMS = Path("results/community_forms.json")
DEFAULT_REPORT = Path("results/community_forms_report.json")

SOURCE_FILE = "gemini-harari-chat-2026-12-15.txt"
SOURCE_PATH = (
    "/home/hash/projects/contextmaxxing/inbox/gemini-harari-chat-2026-12-15.txt"
)

# Sections of the grammar reference that can attest a community form.
GRAMMAR_SECTIONS = ("pronouns", "verbs", "nouns", "honorifics")
SOURCE_RANK = {"grammar_reference": 0, "dataset.slim.json": 1}


# ---------------------------------------------------------------------------
# Record builders
# ---------------------------------------------------------------------------


def _attested(
    form: str, gloss: str, register: str, quote: str, confidence: str = "high"
) -> dict:
    """A form a human wrote in the chat.

    Why speaker_stated is explicit: downstream code must be able to reject
    anything the model produced without trusting a list name.
    """
    return {
        "form": form,
        "gloss": gloss,
        "register": register,
        "evidence": {"quote": quote, "speaker_stated": True},
        "confidence": confidence,
    }


def _inferred(
    form: str,
    gloss: str,
    register: str,
    quote: str,
    confidence: str = "low",
    speaker_note: str = "",
) -> dict:
    """A form the model produced, kept only so it is never mistaken for data.

    Why keep them at all: the chat's model turns contain plausible forms, and a
    future reader of the session needs to see exactly which ones were guesses.
    ``speaker_note`` records a human's reaction without upgrading the form to an
    attestation - the human confirmed the model's output, they did not state it.
    """
    record = {
        "form": form,
        "gloss": gloss,
        "register": register,
        "evidence": {"quote": quote, "speaker_stated": False},
        "inferred_by_model": True,
        "confidence": confidence,
    }
    if speaker_note:
        record["speaker_note"] = speaker_note
    return record


# ---------------------------------------------------------------------------
# Speaker-stated pronouns (line numbers refer to the source chat)
# ---------------------------------------------------------------------------

PRONOUNS = [
    _attested("aan", "I", "neutral", "I - aan"),
    _attested("akhakh", "you (male singular)", "male addressee", "you (male) - akhakh"),
    _attested(
        "akhash", "you (female singular)", "female addressee", "you (female) - akhash"
    ),
    _attested("akhakhach", "you (plural)", "plural", "you (plural) - akhakhach"),
    _attested(
        "akhakhu",
        "you (respect, elders)",
        "honorific",
        "you plural to old ppl (respect) - akhakhu",
    ),
    _attested("enach", "we, us", "neutral", "us/we - enach"),
    _attested("ezo", "he", "neutral", "he - ezo"),
    _attested("eze", "she", "neutral", "she - eze"),
    _attested("ezeyach", "they", "neutral", "they - ezeyach"),
]


# ---------------------------------------------------------------------------
# Speaker-stated verb forms
# ---------------------------------------------------------------------------
# The meleta paradigm is the core of the session.  Where the speaker gave a
# form without a person gloss (the future set), the gloss says so rather than
# borrowing the model's person assignment from the same chat.

VERB_FORMS = [
    # meleta: past affirmative
    _attested("meleta", "to go (infinitive/verbal noun)", "neutral", "To go - meleta"),
    _attested("leta", "he went (past, 3m sg)", "neutral", "he went - ezo leta"),
    _attested("leti", "she went (past, 3f sg)", "neutral", "she went - eze leti"),
    _attested("letu", "they went (past, 3pl)", "neutral", "they went - ezeyach letu"),
    _attested(
        "letkhi", "you (m. sg) went (past)", "male addressee", "you went male - akhakh letkhi"
    ),
    _attested(
        "letshi",
        "you (f. sg) went (past)",
        "female addressee",
        "you went female - akhash letshi",
    ),
    # The speaker wrote akhash (feminine pronoun) with the plural verb; kept
    # exactly as written and reported as a variant instead of being corrected.
    _attested(
        "letkhu",
        "you (pl.) went (past)",
        "plural addressee",
        "you went plural - akhash letkhu",
    ),
    _attested("letna", "we went (past)", "neutral", "We went - letna"),
    _attested("letkhu", "I went (past)", "neutral", "i went is aan letkhu"),
    # meleta: past negative (al- ... -m)
    _attested("alletkhum", "I did not go (past negative)", "neutral", "i didnt go is alletkhum"),
    _attested(
        "alletkhum",
        "you (pl.) did not go (past negative)",
        "plural addressee",
        "so alletkhum is you guys plural didnt go",
    ),
    _attested(
        "alletam", "he did not go (past negative)", "neutral", "he didnt go is alletam"
    ),
    # meleta: present
    _attested(
        "ilitibehalkhu", "I am going (present progressive)", "neutral", "i am going - ilitibehalkhu"
    ),
    _attested(
        "halkhu",
        "I am (present; in 'I am coming home')",
        "neutral",
        "I am coming home. Gar edijibe halkhu",
        "medium",
    ),
    _attested(
        "halkhi",
        "you (m.) are (present; in 'are you coming home')",
        "male addressee",
        "gar tidijibe halkhi",
    ),
    # meleta: future (speaker listed the forms without glossing the persons)
    _attested(
        "tilitinakhu",
        "future of 'to go' (-khu ending; no person gloss given)",
        "neutral",
        "future is tilitinakhu, tilintinash, tilitinakh etc",
    ),
    _attested(
        "tilintinash",
        "future of 'to go' (-sh ending; no person gloss given)",
        "neutral",
        "future is tilitinakhu, tilintinash, tilitinakh etc",
    ),
    _attested(
        "tilitinakh",
        "future of 'to go' (-kh ending; no person gloss given)",
        "neutral",
        "future is tilitinakhu, tilintinash, tilitinakh etc",
    ),
    # meleta: future negative
    _attested(
        "tilitumekhu",
        "negative future of 'to go' (-khu ending; no person gloss given)",
        "neutral",
        "future negation is ti so tilitumekhu, tilitumesh, tilitumekh",
    ),
    _attested(
        "tilitumesh",
        "negative future of 'to go' (-sh ending; no person gloss given)",
        "neutral",
        "future negation is ti so tilitumekhu, tilitumesh, tilitumekh",
    ),
    _attested(
        "tilitumekh",
        "negative future of 'to go' (-kh ending; no person gloss given)",
        "neutral",
        "future negation is ti so tilitumekhu, tilitumesh, tilitumekh",
    ),
    # Negation patterns
    _attested("almeleta", "to not go (negative infinitive)", "neutral", "almeleta to not go"),
    _attested(
        "al-...-m",
        "past negative circumfix (al- + verb + -m)",
        "neutral",
        "u basically add al for itself so almeleta to not go",
    ),
    _attested(
        "ti-...",
        "future/imperfective prefix; negative future also carries -me-",
        "neutral",
        "future negation is ti so tilitumekhu, tilitumesh, tilitumekh",
    ),
    _attested(
        "illitebemelkhum",
        "I am not going anywhere (present negative, il- ... -m)",
        "neutral",
        "Ahad ataym illitebemelkhum im not going anywhere",
    ),
    # Other imperfective forms that were glossed by the speaker or a friend
    _attested(
        "tilitakh",
        "you (m.) go (imperfective)",
        "male addressee",
        "Where are you going? (boy) Ayde tilitakh?",
        "medium",
    ),
    _attested(
        "tilitash",
        "you (f.) go (imperfective)",
        "female addressee",
        "Where are you going? (girl) Ayde tilitash?",
        "medium",
    ),
    _attested(
        "edijibe",
        "I come (in 'I am coming home')",
        "neutral",
        "I am coming home. Gar edijibe halkhu",
        "medium",
    ),
    _attested(
        "tidijibe",
        "you (m.) come (in 'are you coming home')",
        "male addressee",
        "gar tidijibe halkhi",
    ),
    # mosha 'to do'
    _attested("mosha", "to do", "neutral", "to do is mosha"),
    _attested("asha", "he did", "neutral", "he did is ezo asha"),
    _attested("ashti", "she did", "neutral", "eze ashti"),
    _attested("ush", "you (m.) did", "male addressee", "you did is akhakh ush"),
    _attested(
        "ushi",
        "do! (to a woman)",
        "female addressee",
        "Ushi",
        "medium",
    ),
]


# ---------------------------------------------------------------------------
# Speaker-stated phrases and everyday vocabulary
# ---------------------------------------------------------------------------

PHRASES = [
    # Greetings and politeness
    _attested("assalamualaikum", "hello (greeting)", "formal greeting", "Hello assalamualaikum", "medium"),
    _attested("amantakhi", "how are you? (to a boy)", "male addressee", "How are you? (boy) Amantakhi?", "medium"),
    _attested("amantashi", "how are you? (to a girl)", "female addressee", "How are you? (girl) Amantashi?", "medium"),
    _attested("amanintagn", "I am fine", "neutral", "I am fine Alhamdulilah amanintagn", "medium"),
    _attested(
        "amanintegn",
        "I am fine (e-spelling)",
        "neutral",
        "Alhamdulillah amanintegn minkut behalkhi",
    ),
    _attested("sumkhash maninta", "what is your name?", "neutral", "What is your name? Sumkhash maninta?", "medium"),
    _attested("sume Ahmed enta", "my name is Ahmed", "neutral", "My name is Ahmed. Sume Ahmed enta", "medium"),
    _attested("shukran", "thank you", "neutral", "Thank you Shukran", "medium"),
    _attested("aman tekhi", "hello; are you well? (to a man)", "male addressee", "Assalamualaikum aman tekhi"),
    _attested("minkut behalkhi", "how are you doing?", "male addressee", "Alhamdulillah amanintegn minkut behalkhi"),
    _attested("aman haderkhi", "good morning (to a boy)", "male addressee", "Good morning (boy) Aman haderkhi", "medium"),
    _attested("aman hadershi", "good morning (to a girl)", "female addressee", "Good morning (girl) Aman hadershi", "medium"),
    _attested(
        "aman be hadershi",
        "good morning (to a girl; literally 'did you sleep well')",
        "female addressee",
        "Aman be hadershi (literal: did you sleep well) Good morning (to a girl)",
        "medium",
    ),
    # Address and imperatives
    _attested("na'", "come here (to a boy)", "male addressee", "Come here (boy) Na'", "medium"),
    _attested("nay", "come here (to a girl)", "female addressee", "Come here (girl) Nay", "medium"),
    _attested("tegebel", "sit down (to a boy)", "male addressee", "Sit down (boy) Tegebel", "medium"),
    _attested("tegebay", "sit down (to a girl)", "female addressee", "Sit down (girl) Tegebay", "medium"),
    # Place and movement
    _attested("ayde tilitakh", "where are you going? (to a boy)", "male addressee", "Where are you going? (boy) Ayde tilitakh?", "medium"),
    _attested("ayde tilitash", "where are you going? (to a girl)", "female addressee", "Where are you going? (girl) Ayde tilitash?", "medium"),
    _attested("ayde behakhi", "where are you?", "male addressee", "ayde behakhi where are you"),
    _attested("gar edijibe halkhu", "I am coming home", "neutral", "I am coming home. Gar edijibe halkhu", "medium"),
    _attested("gar tidijibe halkhi", "are you coming home?", "male addressee", "It should have been gar tidijibe halkhi for are you coming home."),
    _attested("ahad ataym illitebemelkhum", "I am not going anywhere", "neutral", "Ahad ataym illitebemelkhum im not going anywhere"),
    _attested("meche", "when", "neutral", "meche is when"),
    _attested("minkut", "how", "neutral", "yes minkut is how are"),
    _attested("ayde", "where", "neutral", "Where are you going? (boy) Ayde tilitakh?", "medium"),
    _attested("gar", "home", "neutral", "I am coming home. Gar edijibe halkhu", "medium"),
    # Love and missing someone
    _attested("udakhakh", "I love you (to a boy/man)", "male addressee", "I love you (boy) Udakhakh", "medium"),
    _attested("udeshakh", "I love you (to a girl)", "female addressee", "I love you (girl) Udeshakh", "medium"),
    _attested("udashakh", "I love you (to a male; variant spelling)", "male addressee", "Udashakh (to male) I love you", "medium"),
    _attested("anum udakhakh", "I love you too (to a male)", "male addressee", "Anum udakhakh (to male) I love you too", "medium"),
    _attested("hafkan", "I miss you (to a boy)", "male addressee", "I miss you (boy) Hafkan", "medium"),
    _attested("hafshin", "I miss you (to a girl)", "female addressee", "I miss you (girl) Hafshin", "medium"),
    _attested("hafshign", "I have missed you", "neutral", "Hafshign Ive missed you", "medium"),
    _attested("hafkhush", "I miss you", "neutral", "hafkhush i miss u", "medium"),
    _attested("fizbe hafshign", "I miss you very much", "neutral", "Fizbe hafshign I miss you very much", "medium"),
    # Food and hunger
    _attested("hangur", "food", "neutral", "Hangur Food", "medium"),
    _attested("beleshi", "did you eat? (to a female)", "female addressee", "Beleshi? Did you eat? female (inferred food)", "medium"),
    _attested("hangur balashi", "did you eat food? (more literal)", "neutral", "Hangur balashi? Did you eat food? (more literal)", "medium"),
    _attested("rahabesh", "are you hungry? (to a girl)", "female addressee", "Are you hungry? (girl) Rahabesh?", "medium"),
    _attested("rahabekh", "are you hungry? (to a boy)", "male addressee", "Are you hungry? (boy) Rahabekh?", "medium"),
    _attested("hangur rahabash", "are you hungry for food? (to a girl)", "female addressee", "Are you hungry for food? (girl) Hangur rahabash ?", "medium"),
    _attested("hangur atbelena", "let us eat food", "neutral", "Let's eat food. Hangur Atbelena", "medium"),
    _attested("rahabekh manta", "is it because you are hungry?", "male addressee", "Rahabekh manta? ... Its like is it because you are hungry"),
    _attested("alrahabegnum", "I am not hungry", "neutral", "Yeah alrahabegnum bekhum is when talking to a guy"),
]


# ---------------------------------------------------------------------------
# Model-produced forms: never evidence
# ---------------------------------------------------------------------------

INFERRED = [
    _inferred("alletim", "she did not go (past negative)", "neutral", "She didn't go: alletim (al- + leti + -m)", "medium", "speaker replied 'Yes that is correct'"),
    _inferred("alletnam", "we did not go (past negative)", "neutral", "We didn't go: alletnam (al- + letna + -m)", "medium", "speaker replied 'Yes that is correct'"),
    _inferred("alletum", "they did not go (past negative)", "neutral", "They didn't go: alletum (al- + letu + -m)", "medium", "speaker replied 'Yes that is correct'"),
    _inferred("belekhi", "did you eat? (to a boy)", "male addressee", "would it be Belekhi? (or Balakhi?)", "low", "speaker said a or e are both used, prefers e"),
    _inferred("balakhi", "did you eat? (to a boy; a-spelling)", "male addressee", "would it be Belekhi? (or Balakhi?)", "low", "speaker said a or e are both used, prefers e"),
    _inferred("aman teshi", "are you well? (to a girl)", "female addressee", "does it become Aman teshi?", "low", "not answered"),
    _inferred("aan amanintagn", "I am fine (with pronoun)", "neutral", "would I say Amanintagn (or Aan amanintagn)?", "low", "speaker said Amanintagn is more natural"),
    _inferred("gar edijibe halkhi", "are you coming home? (model's first try)", "male addressee", "Gar edijibe halkhi?", "low", "corrected to gar tidijibe halkhi"),
    _inferred("alrahabegnm", "I am not hungry", "neutral", "Alrahabegnm (or Alrahabekhum)", "low", "speaker corrected the spelling to alrahabegnum"),
    _inferred("alrahabekhum", "you (m.) are not hungry", "male addressee", "Alrahabegnm (or Alrahabekhum)", "low", "speaker wrote 'bekhum is when talking to a guy'"),
    _inferred("ushay", "do! (to a woman)", "female addressee", "Ushay (or Ashay)", "low", "corrected to Ushi"),
    _inferred("ashay", "do! (to a woman)", "female addressee", "Ushay (or Ashay)", "low", "corrected to Ushi"),
    _inferred("meche gar tidijibe halkhi", "when are you coming home?", "male addressee", "Meche gar tidijibe halkhi?", "medium", "speaker replied 'Yes thats correct'"),
    _inferred("ahad ataym albehalkhum", "I am not at ... (invented negative)", "neutral", "Ahad ataym albehalkhum", "low", "no speaker confirmation"),
]


# ---------------------------------------------------------------------------
# Spelling keys
# ---------------------------------------------------------------------------


def variant_key(text: str) -> str:
    """Loose key for matching a colloquial spelling with a scholarly one.

    Why: normalize() already drops diacritics, but the chat also uses ``kh`` for
    the scholarly ``x``, freely writes ``a`` or ``e`` for the same vowel (the
    speaker said so), and doubles letters (``aa``, ``zz``).  Folding exactly
    those, and nothing else, lets ``aan`` meet ``an`` and ``akhakhu`` meet
    ``axāxu`` without pretending ``kh`` and ``sh`` are the same sound.
    """
    s = normalize(text)
    s = s.replace("x", "kh")
    s = s.replace("a", "e")
    folded: list[str] = []
    for char in s:
        if not folded or folded[-1] != char:
            folded.append(char)
    return "".join(folded)


# ---------------------------------------------------------------------------
# Gloss comparison
# ---------------------------------------------------------------------------

# The chat and the dictionary word the same idea differently ("home" vs
# "house", "respect" vs "polite").  Only clear equivalences are folded, and
# each family maps to ONE canonical token - mapping both ways would make
# "home" and "house" swap and stop matching each other.
_GLOSS_SYNONYMS = {
    "home": "house",
    "fine": "well",
    "respect": "polite",
    "respectful": "polite",
    "honorific": "polite",
    "elder": "polite",
    "elders": "polite",
    "deferential": "polite",
}

# Irregular English forms that hide the shared verb.
_GLOSS_STEMS = {
    "went": "go",
    "going": "go",
    "gone": "go",
    "did": "do",
    "done": "do",
    "ate": "eat",
    "am": "be",
    "is": "be",
    "are": "be",
    "was": "be",
    "were": "be",
}


def gloss_tokens(gloss: str) -> set[str]:
    """Content words of a gloss, with the documented synonyms folded in."""
    text = strip_diacritics(gloss or "").casefold()
    text = "".join(c if c.isalnum() else " " for c in text)
    tokens = set()
    for token in text.split():
        token = _GLOSS_STEMS.get(token, token)
        token = _GLOSS_SYNONYMS.get(token, token)
        tokens.add(token)
    return tokens


def gloss_overlap(a: str, b: str) -> int:
    """How many content words two glosses share after folding."""
    return len(gloss_tokens(a) & gloss_tokens(b))


# ---------------------------------------------------------------------------
# Reference index and classification
# ---------------------------------------------------------------------------


def form_variants(form: str) -> list[str]:
    """Split a reference form into its main spelling and ``(also ...)`` ones.

    Why: the grammar reference packs alternates into one cell, e.g.
    ``enach (also inach)``.  Matching only the whole string would miss both
    spellings, so each alternate is indexed as the same entry.
    """
    main = form.split(" (")[0].strip()
    variants = [main] if main else []
    for chunk in form.split("(also ")[1:]:
        inner = chunk.split(")")[0]
        variants.extend(part.strip() for part in inner.split(",") if part.strip())
    return variants


def grammar_entries(grammar: dict) -> list[dict]:
    """Flatten the grammar reference into one comparable record per spelling."""
    entries = []
    for section in GRAMMAR_SECTIONS:
        for item in grammar.get(section, []):
            for form in form_variants(item.get("form", "")):
                entries.append(
                    {
                        "form": form,
                        "gloss": item.get("gloss", ""),
                        "register": item.get("register", ""),
                        "section": section,
                        "category": item.get("category", ""),
                        "source": "grammar_reference",
                    }
                )
    return entries


def dataset_entries(entries: list[dict]) -> list[dict]:
    """Flatten dataset entries into headword plus joined sense definitions."""
    out = []
    for entry in entries:
        headword = entry.get("headword") or ""
        if not headword:
            continue
        gloss = "; ".join(
            (sense.get("definition") or "").strip()
            for sense in entry.get("senses") or []
            if (sense.get("definition") or "").strip()
        )
        out.append(
            {
                "form": headword,
                "gloss": gloss,
                "register": "",
                "section": "dictionary",
                "category": entry.get("part_of_speech", ""),
                "source": "dataset.slim.json",
            }
        )
    return out


class ReferenceIndex:
    """Reference forms indexed once by exact and by folded spelling.

    Why a class: the merged dataset has 31k entries and every community record
    needs the same two lookups.  Indexing once (and caching each entry's gloss
    tokens) keeps a full run fast instead of rescanning the dataset per record.
    """

    def __init__(self, entries: list[dict]):
        self.exact: dict[str, list[dict]] = defaultdict(list)
        self.variant: dict[str, list[dict]] = defaultdict(list)
        for entry in entries:
            item = dict(entry)
            item["gloss_tokens"] = gloss_tokens(item.get("gloss", ""))
            self.exact[normalize(item["form"])].append(item)
            self.variant[variant_key(item["form"])].append(item)


def _best_match(gloss: str, candidates: list[dict]) -> tuple[dict | None, int]:
    """Candidate with the most gloss overlap; ties prefer the grammar reference."""
    tokens = gloss_tokens(gloss)
    best = None
    best_score = -1
    for candidate in candidates:
        score = len(tokens & candidate["gloss_tokens"])
        rank = SOURCE_RANK.get(candidate["source"], 9)
        best_rank = SOURCE_RANK.get(best["source"], 9) if best else 99
        if score > best_score or (score == best_score and rank < best_rank):
            best = candidate
            best_score = score
    return best, best_score


def classify(
    form: str, gloss: str, reference: ReferenceIndex
) -> tuple[str, dict | None, str]:
    """Classify one community form as agree, new or conflict.

    Why the order matters: an exact spelling match with a different meaning is
    a real conflict and is reported.  A mere spelling resemblance is only
    accepted as "agree" when the gloss also overlaps; otherwise it is "new",
    because the folded spellings might be unrelated words (``meche`` 'when' vs
    ``mecha`` 'wash') and a false conflict is worse than an honest "new".
    """
    exact_key = normalize(form)
    exact = reference.exact.get(exact_key, [])
    near = [
        item
        for item in reference.variant.get(variant_key(form), [])
        if normalize(item["form"]) != exact_key
    ]

    best, score = _best_match(gloss, exact)
    if best is not None and score > 0:
        return "agree", best, "exact spelling, compatible gloss"
    if exact:
        return "conflict", best, "same normalized spelling, different gloss"

    best, score = _best_match(gloss, near)
    if best is not None and score > 0:
        return "agree", best, "spelling variant, compatible gloss"
    return "new", None, "no attested match"


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def attested_records() -> list[tuple[str, dict]]:
    """All speaker-stated records tagged with their output section."""
    records = []
    for kind, items in (
        ("pronouns", PRONOUNS),
        ("verb_forms", VERB_FORMS),
        ("phrases", PHRASES),
    ):
        records.extend((kind, item) for item in items)
    return records


def build_forms(reference: ReferenceIndex) -> dict:
    """Cross-check every record and return the four output lists.

    Inferred records are cross-checked too so the field is never missing, but
    they stay in their own list and are excluded from every evidence count.
    """
    result: dict[str, list[dict]] = {
        "pronouns": [],
        "verb_forms": [],
        "phrases": [],
        "inferred_by_model": [],
    }
    for kind, record in attested_records():
        enriched = dict(record)
        verdict, _, _ = classify(record["form"], record["gloss"], reference)
        enriched["cross_check"] = verdict
        result[kind].append(enriched)
    for record in INFERRED:
        enriched = dict(record)
        verdict, _, _ = classify(record["form"], record["gloss"], reference)
        enriched["cross_check"] = verdict
        result["inferred_by_model"].append(enriched)
    return result


def find_spelling_variants(records: list[dict]) -> list[dict]:
    """Group attested words that differ only by the variant_key folds.

    Why word level: the interesting variants (beleshi/balashi, rahabesh/
    rahabash) sit inside longer phrases, so grouping whole records would miss
    them.  Why this key: it is the same documented folding used for
    cross-checking, so a group is exactly 'the chat wrote this word more than
    one way' under the speaker's own a/e convention.  A human should still
    review each group, since the folding can also join homographs.
    """
    groups: dict[str, set[str]] = defaultdict(set)
    for record in records:
        for token in record["form"].split():
            word = token.strip("()[],;:.?!").casefold()
            if word:
                groups[variant_key(word)].add(word)
    variants = [
        {"key": key, "forms": sorted(forms)}
        for key, forms in groups.items()
        if len(forms) > 1
    ]
    variants.sort(key=lambda item: item["forms"])
    return variants


def _confidence_counts(records: list[dict]) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for record in records:
        counts[record["confidence"]] += 1
    return dict(sorted(counts.items()))


def build_report(forms: dict, reference: ReferenceIndex, dataset_note: str = "") -> dict:
    """Counts, agreement counts, conflicts and spelling variants for review."""
    attested = forms["pronouns"] + forms["verb_forms"] + forms["phrases"]
    inferred = forms["inferred_by_model"]

    by_kind = {
        kind: {
            "attested": len(forms[kind]),
            "agree": sum(1 for r in forms[kind] if r["cross_check"] == "agree"),
            "new": sum(1 for r in forms[kind] if r["cross_check"] == "new"),
            "conflict": sum(1 for r in forms[kind] if r["cross_check"] == "conflict"),
        }
        for kind in ("pronouns", "verb_forms", "phrases")
    }

    agreements = []
    conflicts = []
    for record in attested:
        verdict, match, reason = classify(record["form"], record["gloss"], reference)
        if verdict == "agree" and match is not None:
            agreements.append(
                {
                    "form": record["form"],
                    "gloss": record["gloss"],
                    "matched_form": match["form"],
                    "matched_gloss": match["gloss"],
                    "matched_source": match["source"],
                    "reason": reason,
                }
            )
        elif verdict == "conflict" and match is not None:
            conflicts.append(
                {
                    "form": record["form"],
                    "gloss": record["gloss"],
                    "register": record["register"],
                    "matched_form": match["form"],
                    "matched_gloss": match["gloss"],
                    "matched_source": match["source"],
                    "note": (
                        "Same spelling after normalize() but a different meaning; "
                        "review whether this is a homograph or a normalization collision."
                    ),
                }
            )

    cross_check = {
        "attested": {
            "agree": sum(1 for r in attested if r["cross_check"] == "agree"),
            "new": sum(1 for r in attested if r["cross_check"] == "new"),
            "conflict": sum(1 for r in attested if r["cross_check"] == "conflict"),
        },
        "inferred_by_model": {
            "agree": sum(1 for r in inferred if r["cross_check"] == "agree"),
            "new": sum(1 for r in inferred if r["cross_check"] == "new"),
            "conflict": sum(1 for r in inferred if r["cross_check"] == "conflict"),
        },
        "by_kind": by_kind,
    }

    return {
        "source": {
            "file": SOURCE_FILE,
            "path": SOURCE_PATH,
            "published": "2026-12-15",
            "speakers": "Harari speakers (friends of the project owner) teaching the model",
            "note": "Shared Gemini chat; the raw text is not copied into the repository.",
        },
        "method": {
            "attestation": (
                "Only forms a human wrote in the chat count. Forms the model produced "
                "are listed under inferred_by_model, even when a speaker confirmed them."
            ),
            "cross_check": (
                "Each form is matched by harari_ctx.normalize.normalize() against "
                "results/grammar_reference.json and dataset.slim.json; variant_key() "
                "additionally folds x/kh, a/e and doubled letters."
            ),
            "classes": {
                "agree": "same form or documented spelling variant with overlapping gloss",
                "new": "no attested match",
                "conflict": "same normalized spelling but a different gloss",
            },
            "spelling": "Forms are kept exactly as written; variants are listed, not corrected.",
        },
        "counts": {
            "attested_total": len(attested),
            "inferred_by_model_total": len(inferred),
            "by_kind": {kind: len(forms[kind]) for kind in ("pronouns", "verb_forms", "phrases")},
            "attested_by_confidence": _confidence_counts(attested),
            "inferred_by_confidence": _confidence_counts(inferred),
        },
        "cross_check": cross_check,
        "agreements": agreements,
        "conflicts": conflicts,
        "spelling_variants": find_spelling_variants(attested),
        "spelling_variants_note": (
            "Groups are computed with variant_key(); they show a/e and doubled-letter "
            "variants. The pair udakhakh/udashakh also varies kh/sh by the speaker's own "
            "choice and is not grouped by the key."
        ),
        "dataset_note": dataset_note,
    }


def reference_entries(grammar: dict, entries: list[dict]) -> list[dict]:
    """Grammar reference plus dictionary entries, one flat list."""
    return grammar_entries(grammar) + dataset_entries(entries)


def run(
    grammar_path: str | Path = DEFAULT_GRAMMAR,
    dataset_path: str | Path = DEFAULT_DATASET,
    forms_output: str | Path = DEFAULT_FORMS,
    report_output: str | Path = DEFAULT_REPORT,
) -> tuple[dict, dict]:
    """Build the forms and the report and write both result files."""
    grammar = json.loads(Path(grammar_path).read_text(encoding="utf-8"))
    dataset_note = ""
    entries: list[dict] = []
    if Path(dataset_path).exists():
        entries = load_dataset(dataset_path)
    else:
        dataset_note = (
            f"dataset not found at {dataset_path}; cross-check used the grammar reference only"
        )
    reference = ReferenceIndex(reference_entries(grammar, entries))
    forms = build_forms(reference)
    report = build_report(forms, reference, dataset_note)

    forms_output = Path(forms_output)
    forms_output.parent.mkdir(parents=True, exist_ok=True)
    forms_output.write_text(
        json.dumps(forms, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report_output = Path(report_output)
    report_output.parent.mkdir(parents=True, exist_ok=True)
    report_output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return forms, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Intake the shared Harari teaching chat, separating speaker "
        "attestations from model guesses, and cross-check against the reference."
    )
    parser.add_argument("--grammar", type=Path, default=DEFAULT_GRAMMAR)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--forms-output", type=Path, default=DEFAULT_FORMS)
    parser.add_argument("--report-output", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args(argv)

    forms, report = run(
        grammar_path=args.grammar,
        dataset_path=args.dataset,
        forms_output=args.forms_output,
        report_output=args.report_output,
    )
    counts = report["counts"]
    check = report["cross_check"]["attested"]
    print(
        f"attested {counts['attested_total']} "
        f"(pronouns {counts['by_kind']['pronouns']}, "
        f"verbs {counts['by_kind']['verb_forms']}, "
        f"phrases {counts['by_kind']['phrases']}), "
        f"inferred {counts['inferred_by_model_total']}"
    )
    print(
        f"cross-check: agree {check['agree']}, new {check['new']}, "
        f"conflict {check['conflict']}"
    )
    print(
        f"spelling variants: {len(report['spelling_variants'])}; "
        f"wrote {args.forms_output} and {args.report_output}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

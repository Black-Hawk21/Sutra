"""Which texts are copies, and where each story came from (rule CLN-3).

The paper marks near copies by comparing whole texts. Newspapers often print
only the first paragraphs of an agency story, which looks different as a whole.
So a shorter text that sits inside a longer one is also a copy."""
import hashlib
import re
from datetime import timedelta

from .text import WORD
from .units import LETTER

SAMPLE = 4            # keep one piece in four of a long text for the search
KEEP_ALL = 64         # keep every piece of a short one
MIN_CONTAINED = 20    # pieces a text needs before "sits inside" means anything
MAX_CANDIDATES = 50


def words_of(text):
    return [w.lower() for w in WORD.findall(text)]


def pieces(text, size=5):
    """Every run of five words, as 63-bit numbers."""
    words = words_of(text)
    runs = [" ".join(words[i:i + size]) for i in range(max(1, len(words) - size + 1))]
    return {int.from_bytes(hashlib.blake2b(r.encode(), digest_size=8).digest(), "big") >> 1
            for r in runs}


def sample(values):
    return values if len(values) <= KEEP_ALL else {v for v in values if v % SAMPLE == 0}


def same_text(text):
    return hashlib.sha256(" ".join(words_of(text)).encode()).hexdigest()


def _figures(text):
    """{the two words before a figure: the figures found there}."""
    tokens = re.findall(rf"\d+(?:[.,]\d+)*|[{LETTER}]+", text.lower())
    found = {}
    for i, token in enumerate(tokens):
        if token[0].isdigit() and token.isascii():
            place = tuple(tokens[max(0, i - 2):i])
            found.setdefault(place, set()).add(token.replace(",", ""))
    return found


def new_figures(fewer, more):
    """True when the shorter text has figures of its own. Last month's sales
    report reads the same as this month's, and is not a copy of it."""
    first, second = _figures(fewer), _figures(more)
    mine = set().union(*first.values()) if first else set()
    others = set().union(*second.values()) if second else set()
    for place, figures in first.items():
        for figure in figures - second.get(place, figures):
            if not any(_close(figure, other) for other in second[place]):
                return True                        # another figure in the same place
    shared = sum(any(_close(figure, other) for other in others) for figure in mine)
    return shared < 0.5 * len(mine)


def _close(a, b):
    """An editor may round 155.4 to 155."""
    try:
        return abs(float(a) - float(b)) <= 0.02 * abs(float(b))
    except ValueError:
        return False


def is_copy(a, b, rules):
    first, second = pieces(a), pieces(b)
    shared, short = len(first & second), min(len(first), len(second))
    alike = shared >= rules["similarity"] * len(first | second)
    inside = short >= MIN_CONTAINED and shared >= rules["similarity"] * short
    if not (alike or inside):
        return False
    fewer = min(a, b, key=lambda t: len(words_of(t)))
    more = b if fewer is a else a
    return not new_figures(fewer, more)


def credit(text, agencies):
    """The agency a text credits, or None. Only clear forms count: "AP" alone
    is also Andhra Pradesh."""
    edges = text[:300] + "\n" + text[-300:]
    for name, spellings in agencies.items():
        names = "|".join(re.escape(s) for s in spellings)
        near_edge = (rf"\((?:{names})\)|^(?:{names})\s*[:|\-–—]|[\-–—|]\s*(?:{names})\s*$|"
                     rf"(?i:\b(?:source|agency|agencies|by|with inputs from|inputs from)\b)"
                     rf"[\s:\-–—]+(?:{names})\b|^(?:{names})\.?$")
        anywhere = (rf"(?i:\b(?:according to|told|reported by|quoted by|news agency)\b)\s+"
                    rf"(?:news agency\s+)?(?:{names})\b|\b(?:{names})\s+reported\b")
        if re.search(near_edge, edges, re.MULTILINE) or re.search(anywhere, text):
            return name
    return None


def shared_wording(a, b):
    """Share of the shorter text's longer words that the other also uses."""
    first, second = ({w for w in words_of(t) if len(w) > 3} for t in (a, b))
    return len(first & second) / max(1, min(len(first), len(second)))


def find_story(db, version, doc_id, text, agency, available_at, rules):
    """(story_id, origin_id) for one document, looking only at documents that
    were available no later than this one."""
    look = ("SELECT c.doc_id, c.text, c.story_id, c.origin_id, r.available_at FROM clean_document c "
            "JOIN raw_document r ON r.doc_id = c.doc_id "
            "WHERE c.clean_version = :v AND c.text <> '' AND r.available_at <= :t ")
    first = " ORDER BY r.available_at, c.doc_id LIMIT 1"
    exact = db.query(look + "AND c.same_text = :h" + first, v=version, t=available_at,
                     h=same_text(text))
    if exact:
        return exact[0]["story_id"], exact[0]["origin_id"]

    near = db.query("SELECT doc_id FROM shingle WHERE clean_version = :v AND "
                    "value = ANY(CAST(:values AS BIGINT[])) GROUP BY doc_id ORDER BY COUNT(*) DESC, doc_id "
                    f"LIMIT {MAX_CANDIDATES}", v=version, values=sorted(sample(pieces(text))))
    since = available_at - timedelta(days=rules["window_days"])
    found = db.query(look + "AND r.available_at >= :since AND "
                     "c.doc_id = ANY(CAST(:ids AS TEXT[]))", v=version, t=available_at,
                     since=since, ids=[r["doc_id"] for r in near]) if near else []
    matches = [f for f in found if is_copy(text, f["text"], rules)]
    if not matches and agency:
        since = available_at - timedelta(hours=rules["agency_window_hours"])
        matches = [f for f in db.query(look + "AND c.credit = :a AND r.available_at >= :since",
                                       v=version, t=available_at, a=agency, since=since)
                   if shared_wording(text, f["text"]) >= rules["agency_words"]]
    if matches:
        best = min(matches, key=lambda f: (f["available_at"], f["doc_id"]))
        return best["story_id"], best["origin_id"]
    return doc_id, f"{agency}:{doc_id[:16]}" if agency else doc_id

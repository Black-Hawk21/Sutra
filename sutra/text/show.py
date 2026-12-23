"""Shows claims, beliefs and source records, and handles the sheet on which a person
judges 300 claims."""
import json
from collections import Counter
from datetime import date

from .. import clock
from ..clean.run import documents
from ..sheets import read_sheet, write_sheet
from .beliefs import Ledger
from .claims import ANY, BESIDE
from .lists import LEVEL, unit_of
from .periods import ends

FIELDS = ("company", "aspect", "value", "modality", "speaker")
COLUMNS = ("claim_id", "published", "company", "aspect", "value", "period", "modality", "speaker", "quote",
           "language", "url", "right", "what_is_wrong", "note")
WHY = {
    "JOKE": "a joke, counts as attention only",
    "NO_REASON_GIVEN": "a post without a reason, counts as attention only",
    "VIEW_OF_THE_SHARE": "a view of the share, kept for the crowd measures",
    "RUMOUR": "a rumour, held apart until confirmed",
    "RESULT_ALREADY_KNOWN": "the result itself is already known",
    "EXPECTATION_KNOWN_EARLIER": "what analysts expected was already stored before this text",
    "EXPECTATION_QUOTED_WITH_THE_RESULT": "an expectation printed beside the result (rule TXT-5)",
    "PERIOD_UNCLEAR": "the text does not say which period",
    "ORIGIN_ALREADY_USED": "another claim of the same origin was used",
    "TWO_FIGURES": "the text gives two different figures for this, so neither is used",
    "SAID_BEFORE": "the same speaker said the same before",
    "SOURCE_UNPROVEN": "the source has no record yet, or is not listed",
    "SETS_EXPECTATION": "this is now what is expected. The result will be compared with it",
    "NO_EXPECTATION": "nothing was expected, so it only sets the first belief",
}


def amount(value, unit, half=0.0):
    if half:
        return f"{amount(value - half, unit)} to {amount(value + half, unit)}"
    if unit == LEVEL:
        return f"{value:+.1f}".replace(".0", "")
    if unit in ("growth", "points"):
        return f"{value:+.4g}{'%' if unit == 'growth' else ' points'}"
    if unit == "percent":
        return f"{value:.4g}%"
    if unit == "INR" and abs(value) >= 1e7:
        return f"Rs {value / 1e7:,.6g} crore"
    return f"{value:,.6g}" + ("" if unit == "number" else f" {unit}")


def claims_of(db, as_of, company=None, limit=None):
    rows = db.query(
        "SELECT c.*, e.effect, e.reason, b.mean, b.revision, b.surprise FROM claim c JOIN claim_effect e "
        "ON e.claim_id = c.claim_id LEFT JOIN belief b ON b.cause_claim = c.claim_id "
        "WHERE c.available_at <= :t AND c.company_id = COALESCE(CAST(:c AS TEXT), c.company_id) "
        "ORDER BY c.available_at DESC, c.doc_id, c.claim_id", t=clock.aware(as_of), c=company)
    return rows[:limit]


def show_claims(db, as_of, company=None, limit=40):
    rows = claims_of(db, as_of, company)
    for c in rows[:limit]:
        who = c["speaker"] or c["outlet"]
        print(f"{c['available_at'].astimezone(clock.IST):%d %b}  {c['company_id'].partition(':')[2]}: {c['topic']} "
              f"{amount(c['value'], c['unit'], c['half_range'])}, {c['period'] or 'period unclear'}. "
              f"{c['modality']} by {who}")
        print(f"        \"{c['quote'][:150]}\"")
        if BESIDE in c["marks"] and c["effect"] in ("moved", "opened"):
            print(f"        what had been expected before the news. The expectation is now {amount(c['mean'], c['unit'])}")
        elif c["effect"] == "moved":
            print(f"        expected {amount(c['mean'] - c['revision'], c['unit'])}, now "
                  f"{amount(c['mean'], c['unit'])}. surprise {c['surprise']:+.1f}")
        else:
            print(f"        no change: {WHY[c['reason']]}" if c["effect"] != "opened" else f"        {WHY[c['reason']]}")
    print(f"{len(rows)} claims" + (f", the newest {limit} shown" if len(rows) > limit else ""))


def show_beliefs(db, lists, config, as_of, company=None, limit=60):
    """The newest belief on each topic, with how sure it is at as_of."""
    ledger = Ledger(db, lists, config)
    keys = db.query(
        "SELECT DISTINCT company_id, topic, period FROM belief WHERE as_of <= :t "
        "AND company_id = COALESCE(CAST(:c AS TEXT), company_id)", t=clock.aware(as_of), c=company)
    keys.sort(key=lambda k: (k["company_id"], k["topic"], date.min if k["period"] == ANY else ends(k["period"])))
    last, shown, guessed = None, 0, False
    for i, k in enumerate(keys):
        b = ledger.current(k["company_id"], k["topic"], k["period"], as_of)
        before = keys[i - 1] if i else {}
        if b.origin == "expected" and guessed and (before.get("company_id"), before.get("topic")) == (
                b.company_id, b.topic):
            continue                              # of the guesses, only the nearest one
        guessed, shown = b.origin == "expected", shown + 1
        if shown > limit:
            continue
        if b.company_id != last:
            print(last := b.company_id)
        unit = unit_of(b.topic)
        sd = b.variance ** 0.5
        wide = f"{sd:.2g}" if unit in (LEVEL, "growth", "points", "percent") else f"{sd / (abs(b.mean) or 1):.0%}"
        print(f"  {b.topic:<44}{b.period:<11}{amount(b.mean, unit):>18}  give or take {wide}"
              + (", from past figures" if b.origin == "expected" else ""))
    print(f"{shown} beliefs" + (f", {limit} shown" if shown > limit else ""))


def show_sources(db, as_of):
    day = db.query("SELECT MAX(as_of) AS d FROM source_profile WHERE as_of <= CAST(:t AS DATE)", t=as_of)[0]["d"]
    rows = db.query("SELECT * FROM source_profile WHERE as_of = :d ORDER BY claims_total DESC, source_key", d=day) if day else []
    for r in rows:
        first = "" if r["first_share"] is None else f", first with {r['first_share']:.0%} of shared stories"
        checked = (f"{r['claims_right']} of {r['claims_total']} checked claims right" if r["claims_total"]
                   else "nothing checked yet, uses its starting record")
        print(f"  {r['source_key']:<48}{checked}{first}")
    print(f"{len(rows)} sources")


# ---------- the 300 claims a person checks (Section 20.6) ----------
def export_claims(db, version, as_of, path, count=300):
    docs = {d["doc_id"]: d for d in documents(db, version, as_of)}
    rows = [c for c in claims_of(db, as_of) if c["doc_id"] in docs][:count]
    write_sheet(path, COLUMNS, [
        [c["claim_id"], f"{c['available_at'].astimezone(clock.IST):%Y-%m-%d}", c["company_id"].partition(":")[2],
         c["topic"], amount(c["value"], c["unit"], c["half_range"]), c["period"] or "", c["modality"],
         c["speaker"] or f"the text itself ({c['outlet']})", c["quote"], docs[c["doc_id"]]["lang"],
         docs[c["doc_id"]]["url"] or "", "", "", ""] for c in rows])
    return len(rows)


def import_claims(db, path, now=clock.now):
    """Reads the filled sheet. Returns {"all": (right, judged), field: ..., "language xx": ...}."""
    moment, right, judged = now(), Counter(), Counter()
    with db.transaction():
        for number, row in read_sheet(path):
            answer, wrong = row["right"].lower(), row["what_is_wrong"].lower().replace(";", ",")
            if not answer:
                continue
            if answer not in ("yes", "y", "no", "n"):
                raise ValueError(f"row {number}: write yes or no under right, not {answer!r}")
            named = [w.strip() for w in wrong.split(",") if w.strip()]
            if answer.startswith("y") and named:
                raise ValueError(f"row {number}: says yes, but also names something wrong")
            if answer.startswith("n") and (not named or set(named) - set(FIELDS)):
                raise ValueError(f"row {number}: under what_is_wrong, write one or more of {', '.join(FIELDS)}")
            db.insert("claim_label", claim_id=row["claim_id"], labelled_at=moment, wrong=json.dumps(named),
                      note=row["note"])
            for key, good in [("all", not named), (f"language {row['language']}", not named),
                              *((f, f not in named) for f in FIELDS)]:
                judged[key] += 1
                right[key] += good
    return {key: (right[key], judged[key]) for key in judged}

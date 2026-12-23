"""Shows the map and the cards, and handles the sheet on which a person judges 100
quotes."""
from collections import Counter

from .. import clock
from ..clean.companies import FEED
from ..clean.run import documents
from ..sheets import read_sheet, write_sheet
from .cards import card
from .comovement import moves_with
from .nodes import Nodes
from .store import links

COLUMNS = ("edge_id", "doc_id", "published", "link", "number", "quote", "publisher", "url", "quote_supports_it", "note")
STATUS = {"given": "given by you", "proposed": "not proven yet", "supported": "proven", "measured": "proven, with a number",
          "stale": "proof is old", "doubted": "newer texts say no"}
NUMBERS = {"sales": "of sales", "costs": "of costs", "owned": "owned", "output": "of output", "members": "of the group",
           "rate": "rate", "units": "pieces", "growth": "change"}

MANY = 5


def names_of(db):
    return {r["entity_id"]: r["canonical"] for r in db.query("SELECT entity_id, canonical FROM entity")}


def number_text(strength, unit):
    if strength is None:
        return ""
    if unit in ("units",):
        return f"{strength:,.0f} pieces"
    if unit in NUMBERS:
        return f"{100 * strength:.3g}% {NUMBERS[unit]}"
    return f"Rs {strength / 1e7:,.6g} crore" if unit == "INR" and strength >= 1e7 else f"{strength:,.6g} {unit}"


def sentence(link, names, vocabulary):
    says = vocabulary.relations.get(link.rel, {}).get("says", link.rel)
    number = number_text(link.strength, link.unit)
    return f"{names[link.src]} {says} {names[link.dst]}" + (f" ({number})" if number else "")


def show_links(db, vocabulary, as_of, about=None, limit=40):
    """about: a name or an id."""
    names, node = names_of(db), None
    if about:
        nodes = Nodes(db, vocabulary, as_of)
        node = about if about in names else nodes.known(about, tuple(vocabulary.body["kinds"]), f"{about} shares car")
        node = node or next((n for n in names if n.partition(":")[2] == about.lower()), None)
        if node is None:
            print(f"nothing on the map is called {about!r}")
            return
        print(f"{names[node]} ({node})")
    found = links(db, vocabulary, as_of, about=node)
    shown = found if node else [x for x in found if x.status != "given"]
    for link in shown[:limit]:
        print(f"  {sentence(link, names, vocabulary)}: {STATUS[link.status]}"
              + (", first an idea of the AI" if link.origin == "imagined" else ""))
        proof = next((p for p in reversed(link.proofs) if p.supports and p.origin_id != FEED), None)
        if proof:
            print(f"        {proof.known_from.astimezone(clock.IST):%d %b %Y}, {proof.tier}: \"{proof.quote[:150]}\"")
        elif link.why:
            print(f"        idea: {link.why[:160]}")
    count = Counter(x.status for x in found)
    print(f"{len(found)} links" + (f", {limit} shown" if len(shown) > limit else "") + (
        ": " + ", ".join(f"{n} {STATUS[s]}" for s, n in count.most_common()) if found else ""))


FIELD_OF = {"MAKES": "makes or sells", "BUYS": "buyers", "USES_INPUT": "inputs", "SELLS_IN": "sells in", "HAS_PLANT_IN": "plants",
            "TAXES": "rules", "RESTRICTS": "rules", "REQUIRES": "rules", "FUNDS": "rules", "SUPPLIES": "supply",
            "COMPETES_WITH": "rivals", "OWNS_SHARE": "ownership", "SUBSIDIARY_OF": "ownership", "DISTRIBUTES": "supply"}


def show_card(db, vocabulary, company_id, as_of):
    names, c = names_of(db), card(db, vocabulary, company_id, as_of)
    when = f"newest report of {c.report.astimezone(clock.IST):%d %b %Y}" if c.report else "no report has been read yet"
    print(f"{c.name}, as known on {as_of.astimezone(clock.IST):%d %b %Y}. {when}")
    groups, ideas = {}, {}
    for link in c.links:
        other = names[link.dst if link.src == company_id else link.src]
        number, page = number_text(link.strength, link.unit), next((c.pages[e] for e in link.edges if c.pages.get(e)), None)
        if link.rel == "SUPPLIES" and link.dst == company_id:
            number = number.replace("of sales", "of its own sales")
        words = other + (f" {number}" if number else "") + (f" [p. {page}]" if page else "") + (
            "" if link.usable else f" ({STATUS[link.status]})")
        (groups if link.proofs else ideas).setdefault(FIELD_OF.get(link.rel, link.rel), []).append(words)
    for field in dict.fromkeys(FIELD_OF.values()):
        if groups.get(field):
            print(f"  {field + ':':<16}{'; '.join(groups[field])}")
    for r in c.others:
        low, high, page = r["value"], r["high"], f" [p. {r['page']}]" if r["page"] else ""
        percent = r["unit"] == "percent"
        shown = "" if low is None else (f"{100 * low:.4g}" + (f" to {100 * high:.4g}" if high != low else "") + "%") if percent \
            else f"Rs {low:,.0f}" + (f" to {high:,.0f}" if high != low else "")
        print(f"  {r['field'] + ':':<16}{r['item']} {shown}{page}")
    for title, changes in (("would help", c.helps), ("would hurt", c.hurts)):
        facts, thoughts = (list(dict.fromkeys(what for what, how in changes if how == kind)) for kind in ("line", "idea"))
        thoughts = [t for t in thoughts if t not in facts]     # an idea that a line already says
        demand = [f for f in facts if " demand for " in f]
        if len(demand) > MANY:                       # a maker of thirty products
            facts = [*demand[:MANY - 1], f"the same for {len(demand) - MANY + 1} other products",
                     *(f for f in facts if f not in demand)]
        if facts:
            print(f"  {title + ':':<16}{'; '.join(facts)}")
        if thoughts:
            print(f"  {title}, ideas: {'; '.join(thoughts)}")
    for field, items in ideas.items():
        print(f"  idea, {field + ':':<10} {'; '.join(items)}".replace(f" ({STATUS['proposed']})", ""))
    together = moves_with(db, company_id, as_of)
    if together:
        first, last = together[0][2:]
        print(f"  moves with (prices only, {first} to {last}): " + ", ".join(
            f"{names[other]} {value:+.2f}" for other, value, *_ in together[:6]))


# ---------- the 100 quotes a person checks ----------
def export_quotes(db, vocabulary, version, as_of, path, count=100):
    """A spread over all links that were read in a text: the newest of each relation in turn."""
    docs, names = {d["doc_id"]: d for d in documents(db, version, as_of)}, names_of(db)
    groups = {}
    for link in links(db, vocabulary, as_of, ended=True):
        for row in db.query("SELECT e.edge_id, e.strength, e.strength_unit, v.doc_id, v.quote, v.known_from FROM edge e JOIN "
                            "edge_evidence v ON v.edge_id = e.edge_id WHERE e.edge_id = ANY(CAST(:ids AS TEXT[])) "
                            "AND v.stance = 'supports' AND v.origin_id <> :f AND v.known_from <= :t ORDER BY v.known_from DESC, "
                            "v.doc_id", ids=link.edges, f=FEED, t=as_of):
            if row["doc_id"] in docs:
                groups.setdefault(link.rel, []).append((link, row))
    rows, turn = [], 0
    while len(rows) < count and any(turn < len(g) for g in groups.values()):
        rows += [g[turn] for _, g in sorted(groups.items()) if turn < len(g)]
        turn += 1
    table = []
    for link, row in rows[:count]:
        doc = docs[row["doc_id"]]
        says = vocabulary.relations.get(link.rel, {}).get("says", link.rel)
        table.append([row["edge_id"], row["doc_id"], f"{row['known_from'].astimezone(clock.IST):%Y-%m-%d}",
                      f"{names[link.src]} {says} {names[link.dst]}", number_text(row["strength"], row["strength_unit"]),
                      row["quote"], doc["publisher"], doc["url"] or "", "", ""])
    write_sheet(path, COLUMNS, table)
    return len(table)


def import_quotes(db, path, now=clock.now):
    """Reads the filled sheet. Returns (right, judged)."""
    right = judged = 0
    moment = now()
    with db.transaction():
        for number, row in read_sheet(path):
            answer = row["quote_supports_it"].lower()
            if not answer:
                continue
            if answer not in ("yes", "y", "no", "n"):
                raise ValueError(f"row {number}: write yes or no under quote_supports_it, not {answer!r}")
            good = answer.startswith("y")
            db.insert("edge_label", edge_id=row["edge_id"], doc_id=row["doc_id"], labelled_at=moment, supported=good,
                      note=row["note"])
            right, judged = right + good, judged + 1
    return right, judged

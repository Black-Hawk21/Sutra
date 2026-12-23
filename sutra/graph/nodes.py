"""Which thing on the map a name means (rule KG-4). Companies and brands come from
companies.yaml. Everything else, such as groups, inputs and rules, has its names here.

A name that is new makes a new node. A name that only looks like an old one is never
merged by itself: a person is asked, and can merge the two later."""
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

import yaml

from .. import clock
from ..clean.entities import Names
from ..clean.units import LETTER
from ..events.extract import find_quote
from ..schemas import validate

DEFAULT = Path(__file__).parents[1] / "config" / "graph.yaml"
GOODS = {"product", "input"}         # steel is a product of one company and an input of another
SAME, ALIKE = 0.92, 0.80             # likeness of two spellings
MOST_WORDS = 7


class Vocabulary:
    """The fixed lists. All of them come from config/graph.yaml."""

    def __init__(self, path=DEFAULT):
        self.body = json.loads(json.dumps(yaml.safe_load(Path(path).read_text(encoding="utf-8"))))
        validate("graph", self.body)
        self.relations, self.reading = self.body["relations"], self.body["reading"]
        self.vague = {plain(w) for w in self.body["vague"]}
        for name, about in self.relations.items():
            unknown = set(about["numbers"]) - set(self.body["numbers"])
            if unknown:
                raise ValueError(f"graph.yaml: {name} uses unknown numbers {sorted(unknown)}")
        seen = {}
        for kind, nodes in self.body["nodes"].items():
            for main, others in nodes.items():
                for word in {plain(w) for w in (main, *others)}:
                    if seen.setdefault((family(kind), word), main) != main:
                        raise ValueError(f"graph.yaml: {word!r} stands for both {seen[family(kind), word]} and {main}")

    def allows(self, rel, src_kind, dst_kind):
        about = self.relations[rel]
        return src_kind in about["from"] and dst_kind in about["to"]

    def sign(self, rel, dst_kind):
        """1, -1, or 0 when only the text can tell. A rule that makes a thing compulsory
        is good for the thing, and a cost for a company that must comply."""
        about = self.relations[rel]
        return about.get("sign_on_company", about["sign"]) if dst_kind == "company" else about["sign"]

    # ---------- the lists as the prompts show them ----------
    def relation_list(self):
        return "\n".join(f"- {rel}: from {'/'.join(a['from'])}, to {'/'.join(a['to'])}. The first {a['says']} the second"
                         for rel, a in self.relations.items())

    def kind_list(self):
        return "\n".join(f"- {kind}: {means}" for kind, means in self.body["kinds"].items())

    def number_list(self):
        return "\n".join(f"- {name}: {means}" for name, means in self.body["numbers"].items())


def plain(name):
    """One spelling for "the SUVs" and "SUV": small letters, no articles, no plural."""
    name = re.sub(r"[‘’'`\".,()\[\]]", "", name.lower().replace("&", " and "))
    words = [w for w in re.split(r"[\s\-/]+", name) if w not in ("the", "a", "an", "its", "their", "our", "")]
    return " ".join(_singular(w) for w in words)


def _singular(word):
    if not word.isascii() or len(word) < 3 or word.endswith(("ss", "us", "is", "gas")):
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "sses", "buses")):
        return word[:-2]
    return word[:-1] if word.endswith("s") else word


def family(kind):
    """Kinds that are looked up together."""
    return "goods" if kind in GOODS else kind


def kind_of(entity_id):
    return "company" if entity_id.startswith("firm:") else entity_id.partition(":")[0]


def slug(name):
    return re.sub(rf"[^{LETTER}]+", "-", name.lower()).strip("-")

PLANT_AT = re.compile(r"^(?:the )?(?:\w+ )?(?:plant|factory|unit|mine)s? (?:in|at|near) ", re.IGNORECASE)
SORT_AFTER = re.compile(r"(.+?)\s+(?:SUVs?|cars?|vehicles?|models?)", re.IGNORECASE)
SORTS = ("electric", "passenger", "commercial", "utility", "sport", "goods", "motor", "new", "luxury", "compact")


def load_nodes(db, vocabulary):
    """Makes a node for each common thing in graph.yaml. Safe to repeat. The names stay in
    the file, so an edit there counts at once."""
    ids, added = {r["entity_id"] for r in db.query("SELECT entity_id FROM entity")}, 0
    with db.transaction():
        for kind, nodes in vocabulary.body["nodes"].items():
            for main in nodes:
                node_id = f"{kind}:{slug(plain(main))}"
                if node_id not in ids:
                    ids.add(node_id)
                    db.insert("entity", entity_id=node_id, kind=kind, canonical=main)
                    added += 1
    return added


class Nodes:
    """The entity service for the map: every name goes through `find`."""

    def __init__(self, db, vocabulary, as_of):
        self.db, self.vocabulary, self.as_of = db, vocabulary, clock.aware(as_of)
        self.names = Names(db, as_of)
        self.merged = merges(db, as_of)
        self.words = {}                          # {(family, plain name): node}. "Tamil Nadu" is a place and a body
        for r in db.query("SELECT entity_id, name FROM node_name WHERE known_from <= :t ORDER BY known_from, "
                          "entity_id", t=as_of):
            node = self.merged.get(r["entity_id"], r["entity_id"])
            self.words.setdefault((family(kind_of(node)), r["name"]), node)
        for kind, things in vocabulary.body["nodes"].items():        # the owner's file has the last word
            for main, others in things.items():
                node = f"{kind}:{slug(plain(main))}"
                for word in (main, *others):
                    self.words[family(kind), plain(word)] = self.merged.get(node, node)
        self.looks_like = []                     # (new node, old node), for a person

    def known(self, name, kinds, text=""):
        """The node that a name means, or None. kinds: what it may be."""
        wanted = set(kinds) | (GOODS if GOODS & set(kinds) else set())
        if wanted & {"company", "product"}:
            found = {f.entity_id for f in self.names.find(name)}
            exact = self.names.resolve(name, text).entity_id if not found else None
            found = {f for f in found | ({exact} if exact else set()) if kind_of(f) in wanted}
            # "Toyota Innova" names a company and its product. The kind decides.
            if len(found) == 1:
                return self.merged.get(*found, *found)
        return next((self.words[family(k), plain(name)] for k in kinds if (family(k), plain(name)) in self.words), None)

    def named_in(self, quote, name, kind, text=""):
        """Does a quote name this thing, by any of its names? "Steel" is there in स्टील."""
        spelled = f" {plain(quote)} "
        if find_quote(quote, name) or f" {plain(name)} " in spelled:
            return True
        node = self.known(name, (kind,), text)
        return node is not None and (
            any(n == node and f" {word} " in spelled for (_, word), n in self.words.items())
            or any(f.entity_id == node for f in self.names.find(quote)))

    def find(self, name, kind, text="", when=None):
        """The node for a name, made new when needed. None when the name is too vague."""
        if kind == "place":                                   # "plant in Pune" is Pune
            name = PLANT_AT.sub("", name.strip()) or name
        node = self.known(name, (kind,), text)
        if node:
            return node
        word = plain(name)
        # "Mahindra Scorpio SUVs" are the Mahindra Scorpio.
        longer = kind == "product" and SORT_AFTER.fullmatch(name.strip())
        if longer:
            base = longer[1]
            words = base.split()
            proper = len(words) > 1 and all(w[0].isupper() or w[0].isdigit() for w in words) and plain(words[-1]) not in SORTS
            if proper or self.known(base, (kind,), text):
                node = self.find(base, kind, text, when)
                if node:
                    self._call(node, kind, word, when)
                    return node
        if word in self.vocabulary.vague or not re.search(r"[^\W\d_]", word) or len(word.split()) > MOST_WORDS:
            return None
        numbers = re.findall(r"\d+", word)                     # "BS 4" is not "BS 6"
        close, old = max(((SequenceMatcher(None, word, w).ratio(), n) for (f, w), n in self.words.items()
                          if f == family(kind) and re.findall(r"\d+", w) == numbers), default=(0, None))
        if close >= SAME and len(word) > 6:                    # "aluminum" and "aluminium"
            node = old
        else:
            node = f"{'firm' if kind == 'company' else kind}:{slug(word)}"
            if not self.db.query("SELECT 1 AS x FROM entity WHERE entity_id = :id", id=node):
                self.db.insert("entity", entity_id=node, kind=kind, canonical=name.strip()[:120])
            if close >= ALIKE:
                self.looks_like.append((node, old))
        self._call(node, kind, word, when)
        return node

    def _call(self, node, kind, word, when):
        """From now on this word means this node."""
        self.words[family(kind), word] = node
        if not self.db.query("SELECT 1 AS x FROM node_name WHERE entity_id = :id AND name = :n", id=node, n=word):
            self.db.insert("node_name", entity_id=node, name=word, known_from=when or self.as_of)


def merges(db, as_of):
    """{node: what it is now called}, followed to the end."""
    step = {r["from_id"]: r["into_id"] for r in db.query(
        "SELECT from_id, into_id FROM node_merge WHERE known_from <= :t", t=clock.aware(as_of))}
    out = {}
    for start in step:
        end, seen = start, set()
        while end in step and end not in seen:
            seen.add(end)
            end = step[end]
        out[start] = end
    return out


def merge(db, from_id, into_id, reason, now=clock.now):
    """Two nodes turned out to be one thing. Only this function may say so. Nothing is
    rewritten: from now on, every link of the first is read as a link of the second."""
    ids = {r["entity_id"]: r["kind"] for r in db.query(
        "SELECT entity_id, kind FROM entity WHERE entity_id IN (:a, :b)", a=from_id, b=into_id)}
    for node in (from_id, into_id):
        if node not in ids:
            raise ValueError(f"there is no node {node}")
    if from_id.startswith("company:") or from_id == into_id:
        raise ValueError("a company of companies.yaml cannot be merged into something else" if from_id != into_id
                         else "these are the same node")
    if family(ids[from_id]) != family(ids[into_id]):
        raise ValueError(f"a {ids[from_id]} and a {ids[into_id]} cannot be one thing")
    if merges(db, now()).get(into_id, into_id) == from_id:
        raise ValueError("they are merged the other way round already")
    db.insert("node_merge", from_id=from_id, into_id=into_id, known_from=now(), reason=reason)

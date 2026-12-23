"""The simple scores that the text engine must beat (Section 20.6). They may be used
here and nowhere else: a single score never goes to the signal (rule TXT-1)."""
import re

import numpy as np

from .. import clock
from ..clean.copies import words_of
from ..clean.run import documents
from ..events.extract import screen
from ..llm.prompts import template
from .run import companies_in

PROMPT = "p13_sentiment"
GOOD = set("""gain gains growth grew grow rise rises rose rising up higher high record strong stronger
strength robust improve improved improves improvement beat beats exceeded surpass surge surged jump jumped
soar soared profit profitable win wins won award awarded expand expansion approval approved upgrade
upgraded boost boosted healthy recovery recover recovered rebound positive optimistic confident success
successful outperform dividend buyback bonus launch demand momentum best leader मुनाफा बढ़ा बढ़ी बढ़े बढ़कर
वृद्धि मजबूत रिकॉर्ड तेजी जीता मंजूरी""".split())
BAD = set("""loss losses fall falls fell falling decline declined declines drop dropped down lower low weak
weaker weakness slump slumped plunge plunged miss missed misses cut cuts slow slowed slowdown delay delayed
halt halted shut shutdown strike recall recalled probe investigation raid fraud penalty fine fined default
downgrade downgraded lawsuit dispute debt worst worse concern concerns risk risks warning warned pressure
negative pessimistic slip slipped shrink shrank contracted disappoint disappointing disappointed ban banned
resign resigned घाटा गिरा गिरी गिरे गिरावट घटा घटी घटकर कमजोर जुर्माना""".split())


def word_list(text):
    """(good words - bad words) / both. Written for this project."""
    words = words_of(text)
    good, bad = sum(w in GOOD for w in words), sum(w in BAD for w in words)
    return (good - bad) / (good + bad) if good + bad else 0.0


def finbert(name="ProsusAI/finbert", load=None):
    """A function that scores texts with FinBERT on this computer, or None when the
    library is not installed: pip install transformers torch (about 2 GB)."""
    if load is None:
        try:
            from transformers import pipeline as load
        except ImportError:
            return None
    model = load("text-classification", model=name, top_k=None, truncation=True)

    def score(text):
        found = {x["label"].lower(): x["score"] for x in model([text])[0]}
        return found["positive"] - found["negative"]
    return score


def ai_score(client, model, companies, text, doc_id):
    """{company: one score from -1 to 1} by the language model."""
    schema = {"type": "object", "additionalProperties": False, "required": ["scores"], "properties": {
        "scores": {"type": "array", "maxItems": 20, "items": {
            "type": "object", "additionalProperties": False, "required": ["company", "score"],
            "properties": {"company": {"type": "string", "enum": list(companies)},
                           "score": {"type": "number", "minimum": -1, "maximum": 1}}}}}}
    reply = client.ask(model, PROMPT, schema, max_tokens=1500, inputs={
        "companies": "\n".join(f"- {c}: {', '.join(w)}" for c, w in companies.items())},
        documents={"doc_id": doc_id, "text": screen(text)[0]})
    return {x["company"]: x["score"] for x in reply["scores"]}


def scorer_name(model):
    return f"ai: {model.model}, {PROMPT} v{template(PROMPT)[2]}"


def store_scores(db, doc_id, scores, scorer, now=clock.now):
    with db.transaction():
        for company, score in scores.items():
            if not db.query("SELECT 1 AS x FROM text_score WHERE doc_id = :d AND company_id = :c AND scorer = :s",
                            d=doc_id, c=company, s=scorer):
                db.insert("text_score", doc_id=doc_id, company_id=company, scorer=scorer, score=score,
                          scored_at=now())


def score_texts(db, version, as_of, scorer, score, most, makers, names, now=clock.now):
    """Scores the texts whose claims were read and that lack this score, newest first.
    score: takes a cleaned document and its companies, gives {company: score}."""
    docs = {d["doc_id"]: d for d in documents(db, version, as_of)}
    waiting = {}
    for r in db.query(
            "SELECT DISTINCT c.doc_id, c.company_id, c.available_at FROM claim c WHERE c.available_at <= :t "
            "AND NOT EXISTS (SELECT 1 FROM text_score s WHERE s.doc_id = c.doc_id AND s.company_id = c.company_id "
            "AND s.scorer = :s) ORDER BY c.available_at DESC, c.doc_id, c.company_id", t=as_of, s=scorer):
        if r["doc_id"] in docs:
            waiting.setdefault(r["doc_id"], []).append(r["company_id"])
    done = 0
    for doc_id, companies in list(waiting.items())[:most]:
        used = companies_in(docs[doc_id]["text"], names, makers, 100)
        found = score(docs[doc_id], {c: used.get(c, [c]) for c in companies})
        store_scores(db, doc_id, {c: found.get(c, 0.0) for c in companies}, scorer, now)
        done += 1
    return done, len(waiting) - done


class Embedding:
    """Articles as points in a small space, learned from the training texts only:
    word counts, weighted by how rare each word is, reduced to a few dimensions.
    It stands in for an embedding model until one is chosen (Section 8.11)."""

    def __init__(self, texts, size=10, words=3000):
        count = {}
        for text in texts:
            for word in set(self._words(text)):
                count[word] = count.get(word, 0) + 1
        kept = sorted((w for w, n in count.items() if 2 <= n <= 0.5 * len(texts)),
                      key=lambda w: (-count[w], w))[:words]
        self.place = {w: i for i, w in enumerate(kept)}
        self.rare = np.log(len(texts) / np.array([count[w] for w in kept])) if kept else np.zeros(0)
        table = self._table(texts)
        self.middle = table.mean(axis=0)
        _, _, axes = np.linalg.svd(table - self.middle, full_matrices=False)
        self.axes = axes[:size]

    def __call__(self, texts):
        return (self._table(texts) - self.middle) @ self.axes.T

    @staticmethod
    def _words(text):
        return [re.sub(r"\d", "0", w) for w in words_of(text)]

    def _table(self, texts):
        table = np.zeros((len(texts), len(self.place)))
        for row, text in zip(table, texts):
            for word in self._words(text):
                if word in self.place:
                    row[self.place[word]] += 1
        table = np.log1p(table) * self.rare
        length = np.linalg.norm(table, axis=1, keepdims=True)
        return table / np.where(length > 0, length, 1)

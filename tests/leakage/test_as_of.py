"""Rule ARC-1: a read as of time t must not see anything recorded later."""
from datetime import date
from pathlib import Path

import pytest
from conftest import ist

from sutra.db import read_sql

OURS = read_sql("queries/edges_as_of.sql")
PAPER = (Path(__file__).parents[1] / "paper/original/edges_as_of.sql").read_text()


@pytest.fixture
def graph(db):
    """SYNTHETIC. One edge, supported by two copies of one story in January and
    by a separate official record in December."""
    for name in ("group:operators", "product:device"):
        db.insert("entity", entity_id=name, kind=name.split(":")[0], canonical=name)
    for doc, when in (("copy-1", ist(2026, 1, 5)), ("copy-2", ist(2026, 1, 6)),
                      ("record", ist(2026, 12, 17, 18))):
        db.insert("raw_document", doc_id=doc, source_id="test", body="synthetic",
                  available_at=when, fetched_at=when, licence_tag="synthetic")
    db.insert("edge", edge_id="e1", src="group:operators", rel="BUYS", dst="product:device",
              sign=1, origin="extracted", valid_from=date(2026, 1, 1))
    for doc, tier, origin, when in (("copy-1", "news", "agency", ist(2026, 1, 5)),
                                    ("copy-2", "news", "agency", ist(2026, 1, 6)),
                                    ("record", "official", "ministry", ist(2026, 12, 17, 18))):
        db.insert("edge_evidence", edge_id="e1", doc_id=doc, stance="supports", tier=tier,
                  origin_id=origin, quote="synthetic", known_from=when)
    return db


def support(db, when, sql=OURS):
    return {row["tier"]: row["independent_sources"] for row in db.query(sql, t=when)}


def test_KG_2_evidence_appears_only_once_known(graph):
    assert support(graph, ist(2026, 1, 4)) == {}
    assert support(graph, ist(2026, 12, 17)) == {"news": 1}              # copies count once
    assert support(graph, ist(2026, 12, 18)) == {"news": 1, "official": 1}


def test_KG_1_issue_9_closing_an_edge_does_not_rewrite_the_past(graph):
    """On 10 December we learn that the link ended on 1 November."""
    before = support(graph, ist(2026, 12, 1))
    graph.insert("edge_closure", edge_id="e1", valid_to=date(2026, 11, 1),
                 known_from=ist(2026, 12, 10), reason="synthetic")
    assert support(graph, ist(2026, 12, 1)) == before == {"news": 1}
    assert support(graph, ist(2026, 12, 10)) == {}


def test_issue_9_the_papers_way_of_closing_does(graph):
    if graph.postgres:
        pytest.skip("shown once, on DuckDB")
    before = support(graph, ist(2026, 12, 1), PAPER)
    graph.query("DELETE FROM edge_evidence WHERE doc_id = 'record'")
    graph.query("UPDATE edge SET valid_to = :d WHERE edge_id = 'e1'", d=date(2026, 11, 1))
    assert before == {"news": 1} and support(graph, ist(2026, 12, 1), PAPER) == {}


def test_an_edge_is_not_used_before_it_is_true(graph):
    graph.insert("edge", edge_id="e2", src="group:operators", rel="OWNS",
                 dst="product:device", sign=1, origin="extracted", valid_from=date(2026, 12, 18))
    graph.insert("edge_evidence", edge_id="e2", doc_id="copy-1", stance="supports",
                 tier="news", origin_id="agency", quote="synthetic", known_from=ist(2026, 1, 5))
    usable = lambda when: {row["edge_id"] for row in graph.query(OURS, t=when)}
    assert usable(ist(2026, 12, 17, 23, 59)) == {"e1"}
    assert usable(ist(2026, 12, 18, 0, 1)) == {"e1", "e2"}               # midnight in India

"""Golden tests G2 and G3. The figures are the real ones of Section 16. The wording of
the texts and the answers of the model were written by hand."""
import json
from pathlib import Path

import pytest
from conftest import ist
from desk import EXAMPLES, MapDesk
from scripted import GraphReader, link

from sutra import try_graph
from sutra.graph.run import run_graph
from sutra.llm import Client

FIXTURE = Path(__file__).parents[1] / "fixtures" / "gemini_graph_2026_12_24.json"
MPS, MLAS, SCORPIO = "group:member-of-parliament", "group:state-legislator", "product:scorpio"
COUNTED = ("The affidavits of 2024 have been counted. 132 of 538 members of the Lok Sabha own a Toyota Innova, 71 of 538 "
           "members of the Lok Sabha own a Toyota Fortuner, and 65 of 538 members of the Lok Sabha own a Mahindra Scorpio SUV.")
BOUGHT = ("The government of Tamil Nadu bought 123 Mahindra Scorpio SUVs for Rs 15.86 crore on 17 December. The Mahindra "
          "Scorpio SUVs were handed over to the MLAs.")


def owns(car, count):
    return link(("members of the Lok Sabha", "group"), "OWNS", (car, "product"),
                f"{count} of 538 members of the Lok Sabha own a {car}", count, "members", "538")


def purchase():
    scorpio = ("Mahindra Scorpio", "product")
    return [link(("government of Tamil Nadu", "body"), "BUYS", scorpio,
                 "The government of Tamil Nadu bought 123 Mahindra Scorpio SUVs for Rs 15.86 crore", "123", "units"),
            link(("MLAs", "group"), "SUPPLIED_WITH", scorpio, "The Mahindra Scorpio SUVs were handed over to the MLAs")]


def test_all_the_sample_checks_pass(db, config, book, vocabulary):
    intake, version = try_graph.prepare(db, vocabulary)
    result = run_graph(db, intake, book, vocabulary, version, Client(db, config), GraphReader(), try_graph.END,
                       now=lambda: try_graph.END)
    checks = list(try_graph.judge(db, vocabulary, version))
    assert len(checks) == 16 and [c for c in checks if not c[1]] == []
    assert (result.cards, result.dropped) == (1, 0)


def test_the_live_check_says_what_went_wrong(monkeypatch, tmp_path, capsys, book, vocabulary, config):
    from scripted import LINKS
    monkeypatch.chdir(tmp_path)
    assert try_graph.main(GraphReader(), book, config, vocabulary)
    assert "16 of 16 right" in capsys.readouterr().out
    page = (tmp_path / "try-graph.txt").read_text(encoding="utf-8")
    assert "SUVs 62% of sales [p. 41]" in page and "=== p3_card, scripted-reader" in page
    wrong = {**LINKS, "moved together": [link(("Example Motors", "company"), "COMPETES_WITH", ("Example Parts", "company"),
                                              "Shares of Example Motors and Example Parts have moved together all year")]}
    assert not try_graph.main(GraphReader(links=wrong), book, config, vocabulary)
    assert "WRONG  shares that move together are not a link" in capsys.readouterr().out
    assert not try_graph.main(GraphReader(fail_after=2), book, config, vocabulary)
    assert "it stopped early" in capsys.readouterr().out


@pytest.fixture
def real(db, config, book, lists, vocabulary):
    desk = MapDesk(db, config, book, lists, vocabulary)
    desk.intake["publishers"]["measured"].append("myneta.info")
    return desk


def test_G2_three_measured_ownership_rates_in_order(real):
    real.tell(COUNTED, ist(2026, 12, 7), [owns("Toyota Fortuner", "71"), owns("Mahindra Scorpio", "65"),
                                          owns("Toyota Innova", "132")], "myneta.info")
    found = real.links(src=MPS, rel="OWNS")
    assert [(x.dst, round(100 * x.strength, 1), x.status) for x in found] == [
        ("product:innova", 24.5, "measured"), ("product:fortuner", 13.2, "measured"), (SCORPIO, 12.1, "measured")]
    assert all(x.unit == "members" and x.origin == "extracted" for x in found)


def test_G3_the_purchase_is_not_known_before_it_was_reported(real):
    real.tell(BOUGHT, ist(2026, 12, 18, 10), purchase(), "daily.example")
    after = real.links(ist(2026, 12, 18))
    assert {(x.src, x.rel, x.dst) for x in after} == {
        ("body:government-of-tamil-nadu", "BUYS", SCORPIO), (MLAS, "SUPPLIED_WITH", SCORPIO)}
    assert real.links(ist(2026, 12, 2)) == [] and real.links(ist(2026, 12, 18, 9, 59)) == []
    bought = next(x for x in after if x.rel == "BUYS")
    assert (bought.strength, bought.unit) == (123, "units")
    amounts = real.db.query("SELECT words, value, unit FROM edge_number")
    assert amounts == [{"words": "Rs 15.86 crore", "value": pytest.approx(158_600_000), "unit": "INR"}]


def test_the_scorpio_leads_to_a_listed_company_and_the_fortuner_does_not(real):
    """Chains A and B of Section 16.3 can be walked on the map from here."""
    real.tell(BOUGHT, ist(2026, 12, 18, 10), purchase())
    maker = lambda product: [x.src for x in real.links(given=True, about=product, rel="MAKES")]
    assert maker(SCORPIO) == ["company:mahindra"] and maker("product:fortuner") == ["company:toyota-kirloskar"]


def test_what_the_real_model_answered_on_24_december(db, config, book, vocabulary):
    """A recording (prompt p14 v1, replayed with the code as it is now). Gemini missed one link: the steel in the Hindi text.
    The other two misses of that day were ours to put right."""
    texts = json.loads((EXAMPLES / "graph" / "texts.json").read_text(encoding="utf-8"))
    said = json.loads(FIXTURE.read_text(encoding="utf-8"))["answers"]
    starts = {t["title"]: t["body"][:60] for t in texts}
    cards = {"Who buys from us": reply for reply in said["p3_card"].values()}
    reader = GraphReader(links={starts[t]: r["links"] for t, r in said["p14_links"].items()}, cards=cards)
    intake, version = try_graph.prepare(db, vocabulary)
    run_graph(db, intake, book, vocabulary, version, Client(db, config), reader, try_graph.END, now=lambda: try_graph.END)
    wrong = [what for what, right, _ in try_graph.judge(db, vocabulary, version) if not right]
    assert wrong == ["the Hindi text says that Example Motors needs steel"]
    names = {r["canonical"] for r in db.query("SELECT canonical FROM entity")}
    assert not {"Mahindra Scorpio SUVs", "plant in Example Nagar"} & names

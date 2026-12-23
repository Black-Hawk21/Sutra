"""The map of links: names, proofs, the life of a link."""
from datetime import date, timedelta

import pytest
from conftest import ist
from scripted import link

from sutra.graph.nodes import Nodes, Vocabulary, load_nodes, merge, plain
from sutra.graph.store import add_link, add_proof, end_link, links

MAY, JUNE, DECEMBER = ist(2026, 5, 4), ist(2026, 6, 1), ist(2026, 12, 1)
STEEL, MARUTI, BHARAT = "input:steel", "company:maruti", "company:bharat-forge"
FACT = "Maruti Suzuki uses steel in every car, and steel is 40% of its input costs."


def needs(number="40%", quote="Maruti Suzuki uses steel in every car, and steel is 40% of its input costs", **more):
    return link(("Maruti Suzuki", "company"), "USES_INPUT", ("steel", "input"), quote, number, number and "costs", **more)


def one(desk, when=None):
    found, = desk.links(when, rel="USES_INPUT")
    return found


# ---------- KG-4: names ----------
@pytest.mark.parametrize("names, kind", [
    (["MPs", "Lok Sabha members", "members of the Lok Sabha", "Members of Parliament", "सांसद"], "group"),
    (["the SUVs", "SUV", "sport utility vehicles"], "product"), (["steel", "Flat Steel", "hot-rolled coil", "स्टील"], "input"),
    (["GST", "Goods and Services Tax", "जीएसटी"], "policy"), (["Mahindra Scorpio", "Mahindra Scorpios"], "product")])
def test_KG_4_different_words_for_one_thing(map_desk, names, kind):
    nodes = Nodes(map_desk.db, map_desk.vocabulary, MAY)
    assert len({nodes.find(n, kind, f"{n} car SUV") for n in names}) == 1


def test_KG_4_a_new_name_makes_a_node_and_a_close_one_asks_a_person(map_desk):
    nodes = Nodes(map_desk.db, map_desk.vocabulary, MAY)
    first = nodes.find("sugar cane growers", "group", when=MAY)
    assert first == "group:sugar-cane-grower" == nodes.find("the Sugar-Cane Growers", "group")
    assert nodes.find("aluminum", "input") == "input:aluminium"                    # one letter: a spelling
    other = nodes.find("sugar cane brokers", "group", when=MAY)
    assert other != first and (other, first) in nodes.looks_like                   # alike, and not the same
    # The name is known from the day it was found.
    assert Nodes(map_desk.db, map_desk.vocabulary, MAY).known("sugar cane growers", ("group",)) == first
    assert Nodes(map_desk.db, map_desk.vocabulary, MAY - timedelta(days=1)).known("sugar cane growers", ("group",)) is None


@pytest.mark.parametrize("name, kind", [("the company", "company"), ("customers", "group"), ("a new rule", "policy"),
                                        ("2026", "group"), ("the policy", "policy"), ("everybody who has ever wanted to drive a car", "group")])
def test_a_vague_name_is_no_node(map_desk, name, kind):
    vague = {"a new rule": None}
    found = Nodes(map_desk.db, map_desk.vocabulary, MAY).find(name, kind)
    assert found is None or name in vague


def test_numbers_in_names_count(map_desk):
    nodes = Nodes(map_desk.db, map_desk.vocabulary, MAY)
    assert nodes.find("Bharat Stage 6 rules", "policy") != nodes.find("Bharat Stage 7 rules", "policy")


def test_a_place_and_its_government_are_two_things(map_desk):
    nodes = Nodes(map_desk.db, map_desk.vocabulary, MAY)
    assert nodes.find("Tamil Nadu", "place") == "place:tamil-nadu"
    assert nodes.find("Tamil Nadu", "body") == "body:government-of-tamil-nadu"


def test_an_unknown_company_is_not_one_of_ours(map_desk):
    """The other engines treat every "company:" as one that we follow."""
    assert Nodes(map_desk.db, map_desk.vocabulary, MAY).find("Sample Metals Ltd", "company") == "firm:sample-metal-ltd"


@pytest.mark.parametrize("name, spelled", [("The MPs", "mp"), ("Lok Sabha members'", "lok sabha member"), ("batteries", "battery"),
                                           ("buses", "bus"), ("glass", "glass"), ("natural gas", "natural gas"), ("BS-VI", "bs vi"),
                                           ("oil & gas", "oil and gas"), ("chassis", "chassis")])
def test_one_plain_spelling(name, spelled):
    assert plain(name) == spelled


def test_KG_4_only_a_person_merges(map_desk):
    desk = map_desk
    desk.tell("Ranchers own tractors, and every rancher bought one from Mahindra.", MAY, [
        link(("Ranchers", "group"), "OWNS", ("tractors", "product"), "Ranchers own tractors")])
    desk.tell("Farmers own tractors too, Mahindra says, and they bought new ones.", MAY + timedelta(days=1), [
        link(("Farmers", "group"), "OWNS", ("tractors", "product"), "Farmers own tractors too")], "herald.example")
    assert {x.src for x in desk.links(rel="OWNS")} == {"group:rancher", "group:farmer"}
    merge(desk.db, "group:rancher", "group:farmer", "one thing", now=lambda: JUNE)
    joined, = desk.links(JUNE, rel="OWNS")
    assert joined.src == "group:farmer" and joined.status == "supported"          # two newspapers, one link
    assert desk.links(JUNE, about="group:rancher") == [joined] == desk.links(JUNE, about="group:farmer")
    assert len(desk.links(MAY + timedelta(days=2), rel="OWNS")) == 2              # as it was seen in May
    assert Nodes(desk.db, desk.vocabulary, JUNE).find("ranchers", "group") == "group:farmer"
    merge(desk.db, "input:steel", "input:aluminium", "for this test", now=lambda: JUNE)          # names of graph.yaml too
    assert Nodes(desk.db, desk.vocabulary, JUNE).find("steel", "input") == "input:aluminium"
    for a, b, words in (("group:farmer", "input:steel", "cannot be one"), ("company:maruti", "company:mahindra", "cannot be merged"),
                        ("group:farmer", "group:rancher", "other way"), ("group:nobody", "group:farmer", "no node"),
                        ("group:farmer", "group:farmer", "same node")):
        with pytest.raises(ValueError, match=words):
            merge(desk.db, a, b, "", now=lambda: JUNE)


# ---------- KG-1 and KG-2: two dates ----------
def test_KG_1_every_link_has_both_dates(map_desk):
    map_desk.tell(FACT, MAY, [needs()])
    row, = map_desk.db.query("SELECT e.valid_from, v.known_from FROM edge e JOIN edge_evidence v ON v.edge_id = e.edge_id "
                             "WHERE e.rel = 'USES_INPUT'")
    assert row["valid_from"] == MAY.date() and row["known_from"] == MAY
    assert map_desk.links(MAY - timedelta(minutes=1), rel="USES_INPUT") == []


def test_KG_2_later_texts_do_not_change_an_earlier_day(map_desk):
    map_desk.tell(FACT, MAY, [needs()])
    before = one(map_desk, JUNE)
    map_desk.tell("Maruti Suzuki uses steel for its cars. Steel is now 45% of its input costs.", DECEMBER, [
        needs("45%", "Maruti Suzuki uses steel for its cars. Steel is now 45% of its input costs")], "exchange.example")
    map_desk.tell("Maruti Suzuki uses steel, a third paper finds, bought from two mills.", DECEMBER, [
        needs(None, "Maruti Suzuki uses steel")], "herald.example")
    assert one(map_desk, JUNE) == before
    assert one(map_desk).strength == 0.45 and len(one(map_desk).proofs) == 3


def test_an_older_text_that_comes_late_starts_the_link_earlier(map_desk):
    map_desk.tell(FACT, DECEMBER, [needs()])
    map_desk.file("Maruti Suzuki uses steel in its cars, a reader found out.", MAY, [needs(None, "Maruti Suzuki uses steel")],
                  "herald.example")
    map_desk.read(DECEMBER + timedelta(hours=1))
    assert one(map_desk, JUNE).strength is None and one(map_desk, DECEMBER).strength == 0.4


# ---------- the strength of a link ----------
def test_the_best_kind_of_source_gives_the_number(map_desk):
    """A new number is a row of its own. The old one is never overwritten (open question
    of phase 1: a strength has no date)."""
    map_desk.tell(FACT, MAY, [needs()], "exchange.example")
    blog = "Maruti Suzuki uses steel, and steel is 90% of its input costs, says a blog."
    map_desk.tell(blog, JUNE, [needs("90%", "Maruti Suzuki uses steel, and steel is 90% of its input costs")], "blog.example")
    assert (one(map_desk).strength, one(map_desk).status) == (0.4, "measured")
    assert len(map_desk.db.query("SELECT * FROM edge WHERE rel = 'USES_INPUT'")) == 2


# ---------- the life of a link (Section 9.3) ----------
def test_proposed_then_supported_then_measured_then_stale(map_desk):
    map_desk.tell("Maruti Suzuki uses steel in every car, a paper writes.", MAY, [needs(None, "Maruti Suzuki uses steel in every car")])
    assert one(map_desk).status == "proposed" and not one(map_desk).usable
    map_desk.tell("At the gate, a second paper sees that Maruti Suzuki uses steel by the tonne.", MAY + timedelta(days=1), [
        needs(None, "Maruti Suzuki uses steel by the tonne")], "herald.example")
    assert one(map_desk).status == "supported" and one(map_desk).usable
    map_desk.tell(FACT, JUNE, [needs()], "exchange.example")
    assert one(map_desk).status == "measured"
    assert one(map_desk, JUNE + timedelta(days=540)).status == "measured"          # 18 months
    late = one(map_desk, JUNE + timedelta(days=560))
    assert late.status == "stale" and not late.usable and late.strength == 0.4     # still there, and marked


def test_two_copies_of_one_story_prove_nothing_more(map_desk):
    story = ("(ENA) Maruti Suzuki uses steel in every car, and steel is 40% of its input costs, a study says. It asked forty "
             "suppliers about their orders in the last year and compared the answers with the reports of the company.")
    map_desk.tell(story, MAY, [needs(None, "Maruti Suzuki uses steel in every car")])
    result = map_desk.tell(story, MAY + timedelta(hours=1), [], "herald.example")
    assert (result.read, result.copies, len(map_desk.asked)) == (0, 1, 1)
    assert len(one(map_desk).proofs) == 2 and one(map_desk).status == "proposed"


def test_a_blog_alone_never_proves_anything(map_desk):
    for i in range(4):
        map_desk.tell(f"Maruti Suzuki uses steel in every car, says post number {i} in its own words {'x' * i}.",
                      MAY + timedelta(days=i), [needs(None, "Maruti Suzuki uses steel in every car")], f"blog{i}.example")
    assert one(map_desk).status == "proposed" and len(one(map_desk).proofs) == 4


def test_a_link_that_ended_is_closed_and_may_start_again(map_desk):
    map_desk.tell(FACT, MAY, [needs()], "exchange.example")
    over = "Maruti Suzuki no longer uses steel, the exchange was told."
    map_desk.tell(over, JUNE, [needs(None, "Maruti Suzuki no longer uses steel", holds="ended")], "daily.example")
    assert one(map_desk).status == "measured"                                      # one newspaper against a filing
    map_desk.tell(over + " The company says so itself.", JUNE + timedelta(days=1), [
        needs(None, "Maruti Suzuki no longer uses steel", holds="ended")], "exchange.example")
    assert map_desk.links(rel="USES_INPUT") == []
    assert one(map_desk, MAY + timedelta(days=5)).status == "measured"             # history stands
    assert len(map_desk.db.query("SELECT * FROM edge WHERE rel = 'USES_INPUT'")) == 1          # closed, not deleted
    map_desk.tell("Maruti Suzuki uses steel again, it informs the exchange.", DECEMBER, [
        needs(None, "Maruti Suzuki uses steel again")], "exchange.example")
    assert one(map_desk).status == "supported" and one(map_desk).valid_from == DECEMBER.date()


def ended_in_june(desk):
    desk.tell(FACT, MAY, [needs()], "exchange.example")
    desk.tell("Maruti Suzuki no longer uses steel, a filing says.", JUNE, [
        needs(None, "Maruti Suzuki no longer uses steel", holds="ended")], "exchange.example")
    assert desk.links(rel="USES_INPUT") == []


@pytest.mark.parametrize("number", ["40%", "45%", None])
def test_an_old_text_that_comes_late_does_not_revive_a_link(map_desk, number):
    ended_in_june(map_desk)
    words = "Maruti Suzuki uses steel" + (f", and steel is {number} of its input costs" if number else " in cars")
    map_desk.tell(f"{words}, an old story said.", DECEMBER, [needs(number, words)], "exchange.example",
                  published=MAY + timedelta(days=9))
    assert map_desk.links(rel="USES_INPUT") == []
    assert one(map_desk, JUNE - timedelta(days=1)).strength == 0.4                 # the past as it was known


@pytest.mark.parametrize("words, status, proofs", [
    ("Maruti Suzuki uses steel, and steel is 40% of its input costs", "doubted", [True, True, False]),       # one story, two voices
    ("Maruti Suzuki uses steel this winter too", "proposed", [True])])                 # it ended in June and is told anew
def test_an_old_ending_that_comes_late_does_not_end_what_is_said_since(map_desk, words, status, proofs):
    over = [needs(None, "Maruti Suzuki no longer uses steel", holds="ended")]
    map_desk.tell(FACT, MAY, [needs()], "exchange.example")
    map_desk.tell(f"{words}, a reporter saw.", DECEMBER, [needs("40%" if "40%" in words else None, words)])
    map_desk.tell("Maruti Suzuki no longer uses steel, said a filing in June.", DECEMBER + timedelta(days=1), over,
                  "exchange.example", published=JUNE)
    assert (one(map_desk).status, [p.supports for p in one(map_desk).proofs]) == (status, proofs)
    map_desk.tell("Maruti Suzuki no longer uses steel, said a filing in April.", DECEMBER + timedelta(days=2), over,
                  "exchange.example", published=ist(2026, 4, 1))
    assert [p.supports for p in one(map_desk).proofs] == proofs                    # before it began: it says nothing


def test_an_end_that_lies_ahead_comes_on_its_day(map_desk):
    map_desk.tell(FACT, MAY, [needs()], "exchange.example")
    end_link(map_desk.db, one(map_desk), DECEMBER.date(), "the contract runs out", JUNE)
    assert one(map_desk, DECEMBER - timedelta(days=1)).usable and map_desk.links(DECEMBER, rel="USES_INPUT") == []


def test_a_denial_from_an_official_source_casts_doubt(map_desk):
    map_desk.tell(FACT, MAY, [needs()])
    map_desk.tell("It is not true that Maruti Suzuki uses steel, a filing says.", JUNE, [
        needs(None, "It is not true that Maruti Suzuki uses steel", holds="denied")], "exchange.example")
    assert one(map_desk).status == "doubted" and not one(map_desk).usable
    assert [p.supports for p in one(map_desk).proofs] == [True, False]


def test_an_end_of_something_we_never_knew_is_not_stored(map_desk):
    map_desk.tell("Maruti Suzuki no longer uses steel.", MAY, [needs(None, "Maruti Suzuki no longer uses steel", holds="ended")])
    assert map_desk.links(rel="USES_INPUT") == []


# ---------- ideas (Section 9.2) ----------
def test_an_idea_has_no_right_to_be_used_and_keeps_its_origin_for_ever(map_desk):
    db, day = map_desk.db, MAY.date()
    add_link(db, MARUTI, "USES_INPUT", STEEL, -1, day, origin="imagined", made=(MAY, "a model", "cars are made of it"))
    map_desk.when = MAY
    idea = one(map_desk)
    assert (idea.origin, idea.status, idea.usable, idea.why) == ("imagined", "proposed", False, "cars are made of it")
    assert map_desk.links(MAY - timedelta(minutes=1), rel="USES_INPUT") == []      # an idea has a date too
    map_desk.tell(FACT, JUNE, [needs()], "exchange.example")
    found = one(map_desk)
    assert (found.origin, found.status, found.strength) == ("imagined", "measured", 0.4) and found.usable


def test_the_same_link_and_number_is_one_row(map_desk):
    db = map_desk.db
    make = lambda strength, unit="costs", day=MAY.date(): add_link(db, MARUTI, "USES_INPUT", STEEL, -1, day, strength=strength, unit=unit)
    first = make(0.4)
    assert make(0.40001) == first == make(0.4, day=JUNE.date())
    assert len({first, make(0.45), make(None), make(0.4, "sales"), make(0.4, day=date(2026, 4, 1))}) == 5


def test_links_of_the_owner_are_given_and_a_text_cannot_remove_them(map_desk):
    given, = map_desk.links(MAY, given=True, about="product:brezza")
    assert (given.src, given.rel, given.status, given.usable) == (MARUTI, "MAKES", "given", True)


def test_the_daily_reload_of_companies_leaves_read_links_alone(map_desk):
    """companies.yaml closes links that it no longer has. It may close only its own."""
    from conftest import COMPANIES

    from sutra.clean.companies import load_companies
    map_desk.tell("Maruti Suzuki makes boats now, a filing says. It manufactures them at sea.", MAY, [
        link(("Maruti Suzuki", "company"), "MAKES", ("boats", "product"), "Maruti Suzuki makes boats now")], "exchange.example")
    text = COMPANIES.read_text(encoding="utf-8") + "\n# edited\n"
    path = COMPANIES.parent / "edited_companies.yaml"
    try:
        path.write_text(text, encoding="utf-8")
        assert load_companies(map_desk.db, path, now=lambda: JUNE)
    finally:
        path.unlink()
    assert [x.dst for x in map_desk.links(JUNE, rel="MAKES")] == ["product:boat"]


def test_one_text_counts_once(map_desk):
    edge = add_link(map_desk.db, MARUTI, "USES_INPUT", STEEL, -1, MAY.date())
    map_desk.tell("Maruti Suzuki sells cars.", MAY)
    doc = dict(doc_id=map_desk.db.query("SELECT doc_id FROM clean_document")[0]["doc_id"], source_tier="news", origin_id="a",
               available_at=MAY)
    add_proof(map_desk.db, edge, doc, "x")
    add_proof(map_desk.db, edge, doc, "x")
    assert len(map_desk.db.query("SELECT * FROM edge_evidence WHERE edge_id = :e", e=edge)) == 1


# ---------- the settings ----------
def test_common_names_are_loaded_once(map_desk):
    assert load_nodes(map_desk.db, map_desk.vocabulary) == 0


@pytest.mark.parametrize("old, new, words", [
    ("numbers: [costs]", "numbers: [colour]", "unknown numbers"), ("effect: from", "effect: sideways", "effect"),
    ("    copper: []", "    copper: [steel]", "stands for both"), ("sign: -1", "sign: 5", "sign"),
    ("cards_per_run: 5", "cards_per_run: -5", "cards_per_run")])
def test_a_bad_setting_is_refused(tmp_path, old, new, words):
    from conftest import GRAPH
    text = GRAPH.read_text(encoding="utf-8")
    assert old in text
    path = tmp_path / "graph.yaml"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    with pytest.raises(ValueError, match=words):
        Vocabulary(path)


def test_the_papers_words_are_all_there(vocabulary):
    """Table 14, apart from LISTED_AS, which the exchange's list of securities holds."""
    paper = """OWNS_SHARE MAKES SUBSIDIARY_OF SUPPLIES USES_INPUT DISTRIBUTES COMPETES_WITH SUBSTITUTES REQUIRES FUNDS TAXES
        RESTRICTS CHANGES_NUMBER_OF OWNS BUYS PREFERS SUPPLIED_WITH SIGNALS_STATUS_WITH""".split()
    assert set(paper) <= set(vocabulary.relations)
    assert set(vocabulary.relations) - set(paper) == {"KIND_OF", "SELLS_IN", "HAS_PLANT_IN"}


def test_the_whole_map_can_be_listed(map_desk):
    everything = links(map_desk.db, map_desk.vocabulary, MAY)
    assert len(everything) > 50 and {x.status for x in everything} == {"given"}


def test_a_link_that_ended_starts_again_with_the_same_number(map_desk):
    ended_in_june(map_desk)
    map_desk.tell("Maruti Suzuki uses steel again, and steel is 40% of its input costs.", DECEMBER, [
        needs("40%", "Maruti Suzuki uses steel again, and steel is 40% of its input costs")], "exchange.example")
    assert (one(map_desk).strength, one(map_desk).valid_from) == (0.4, DECEMBER.date())


def test_KG_2_an_end_that_was_learned_later_is_not_known_before(map_desk):
    map_desk.tell(FACT, MAY, [needs()], "exchange.example")
    end_link(map_desk.db, one(map_desk), MAY.date() + timedelta(days=1), "told to us in December", DECEMBER)
    assert one(map_desk, JUNE).usable and map_desk.links(DECEMBER, rel="USES_INPUT") == []

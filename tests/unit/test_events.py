"""Stories, novelty, surprise and the run itself. Everything here is SYNTHETIC."""
import csv
from datetime import timedelta

import pytest
from conftest import COMPANIES, ist
from scripted import Reader, event, fact

from sutra.clean.companies import load_companies
from sutra.clean.run import clean
from sutra.connectors.text import TextIntake, remove
from sutra.events.novelty import _same_name, load_stories
from sutra.events.run import run_events, starts_search
from sutra.events.show import export_labels, import_labels, show_stories
from sutra.llm import Client

DAY = ist(2026, 12, 1, 10, 0)
LAW = "Motor Vehicles (Example) Bill"


class World:
    def __init__(self, db, intake, config, book):
        self.db, self.intake, self.config, self.book = db, intake, config, book
        self.reader, self.results = Reader({}), []
        load_companies(db, COMPANIES, now=lambda: DAY - timedelta(days=1))

    def text(self, words, *events, day=0, site="a.gov.in", feed="json", run=True, key=None, **more):
        """Adds a text on a day, tells the reader what is in it, and runs."""
        self.reader.answers[key or words] = list(events)
        when = DAY + timedelta(days=day)
        TextIntake(self.db, self.intake, now=lambda: when).add(
            {"url": f"https://{site}/{len(words)}-{day}", "body": words, **more}, feed)
        return self.run(when) if run else None

    def run(self, when, **more):
        self.version, _ = clean(self.db, self.intake, when)
        result = run_events(self.db, self.intake, self.config, self.book, self.version,
                            Client(self.db, self.config), self.reader, when, now=lambda: when, **more)
        self.results.append(result)
        return result

    def stories(self, day=999):
        return list(load_stories(self.db, self.book, self.version,
                                 DAY + timedelta(days=day)).values())


@pytest.fixture
def world(db, intake, config, book):
    return World(db, intake, config, book)


def law(stage, quote, name=LAW, **more):
    return event("policy.mandate", stage, quote, None, None, fact(name), **more)


def steps(story):
    return [(s.stage, round(s.surprise, 2)) for s in story.steps]


# ---------- EVT-2, EVT-4, EVT-6 ----------
def test_a_law_moves_up_and_each_step_has_its_surprise(world):
    world.text(f"The {LAW} was introduced by the ministry", law("introduced", "was introduced by the"))
    world.text(f"The {LAW} has passed one house", law("passed_one_house", "has passed one house"), day=2)
    world.text(f"The {LAW} is now in force for all", law("in_force", "is now in force for all"), day=9)
    story, = world.stories()
    assert steps(story) == [("introduced", .20), ("passed_one_house", .30), ("in_force", .02)]
    # The last step is certain, but nobody was surprised. It is stored and starts nothing.
    assert [starts_search(s, world.config) for s in story.steps] == [True, True, False]
    # For a link found late, count from the start of the story.
    assert story.surprise_since_start == pytest.approx(.75)


def test_EVT_2_a_new_attempt_can_repeat_the_same_stages(world):
    story = [("introduced", "was introduced by the"), ("failed", "was defeated in the house"),
             ("introduced", "was brought back and introduced"), ("failed", "was defeated once more"),
             ("introduced", "was introduced a third time")]
    for day, (stage, quote) in enumerate(story):
        world.text(f"The {LAW} {quote} today, bill news {day}", law(stage, quote), day=day * 30)
    only, = world.stories()
    assert [s.stage for s in only.steps] == [stage for stage, _ in story]
    assert steps(only)[1] == ("failed", -.43)


def test_an_earlier_step_told_again_is_not_news(world):
    world.text(f"The {LAW} has passed both houses", law("passed_both_houses", "has passed both houses"))
    result = world.text(f"Explained: how the {LAW} was introduced by the ministry and why",
                        law("introduced", "was introduced by the ministry"), day=1)
    assert result.new_steps == [] and len(world.stories()[0].steps) == 1


def test_a_false_report_does_not_block_the_true_story(world):
    rumour = world.text(f"Readers say the {LAW} has passed both houses of parliament",
                        law("passed_both_houses", "has passed both houses"), site="blog.example")
    assert len(rumour.new_steps) == 1 and world.stories()[0].now.stage == "passed_both_houses"
    world.text(f"The {LAW} was introduced by the ministry", law("introduced", "was introduced by the"),
               day=1)
    story, = world.stories()
    assert story.now.stage == "introduced" and story.now.confirmed
    assert steps(story)[1] == ("introduced", .20)          # not a fall from the false 0.90
    world.text(f"Readers now say the {LAW} is in force across parliament",
               law("in_force", "is in force across"), site="blog.example", day=2)
    assert world.stories()[0].now.stage == "introduced"       # a later rumour moves nothing


def test_the_same_failure_told_again_is_not_a_second_failure(world):
    world.text(f"The {LAW} was defeated in the house", law("failed", "was defeated in the house"))
    result = world.text(f"Why the {LAW} was defeated in the house last week",
                        law("failed", "was defeated in the house last week"), day=6)
    assert result.new_steps == [] and len(world.stories()[0].steps) == 1


def test_an_older_text_added_late_is_read_for_itself(world):
    """It is a copy of a text we have, but it came first. So the event is older."""
    words = (f"The {LAW} was introduced by the ministry after a long debate. The bill asks makers of motor "
             "vehicles to fit a safety device in every new bus and truck from next April onwards.")
    world.text(words, law("introduced", "was introduced by the"), day=5)
    TextIntake(world.db, world.intake, now=lambda: DAY + timedelta(days=6)).add(
        {"url": "https://b.gov.in/old", "body": words, "date": (DAY - timedelta(days=1)).isoformat()},
        "json", backfill=True)
    assert world.run(DAY + timedelta(days=6)).read == 1
    assert world.stories(day=1)[0].now.stage == "introduced"


def test_an_official_copy_does_not_hide_the_earlier_report(world):
    """Official texts are read first. The older report of the same words must still
    be read, or the event would be dated a day late."""
    words = (f"The {LAW} was introduced by the ministry after a long debate. The bill asks makers of motor "
             "vehicles to fit a safety device in every new bus and truck from next April onwards.")
    for day, site in enumerate(("thehindu.com", "b.gov.in")):
        world.text(words + " " * day, law("introduced", "was introduced by the"), day=day, site=site,
                   run=False, key="was introduced by")
    assert world.run(DAY + timedelta(days=1), limit=1).read == 1
    assert world.run(DAY + timedelta(days=1)).read == 1
    assert world.stories(day=0)[0].now.stage == "introduced"


def test_ARC_1_a_company_is_not_linked_before_we_knew_its_name(world):
    TextIntake(world.db, world.intake, now=lambda: DAY).add(
        {"url": "https://b.gov.in/old", "body": "Maruti Suzuki won an order for vans",
         "date": "2026-11-01T10:00:00+05:30"}, "json", backfill=True)
    world.reader.answers["Maruti"] = [event("corporate.order_win", "agreed", "won an order for vans",
                                            fact("Maruti Suzuki"))]
    world.run(DAY)
    row, = world.db.query("SELECT entity_id, known_from FROM event_entity")
    assert row["entity_id"] == "company:maruti" and row["known_from"] == DAY - timedelta(days=1)


def test_a_repeat_adds_proof_and_a_new_number_is_a_new_step(world):
    won = lambda quote, *numbers: event("corporate.order_win", "agreed", quote, fact("Mahindra & Mahindra"),
                                        None, fact("order for police vans"), quantities=numbers)
    world.text("Mahindra & Mahindra won an order for police vans today", won("won an order for police vans"),
               site="thehindu.com")
    assert not world.stories()[0].now.confirmed
    again = world.text("Officials say Mahindra & Mahindra was given the order for police vans by the state",
                       won("was given the order for police vans"), site="livemint.com")
    assert again.new_steps == [] and world.stories()[0].now.confirmed
    more = world.text("The order for police vans is worth Rs 40 crore, says Mahindra & Mahindra in a note",
                      won("The order for police vans is worth", ("value", "Rs 40 crore", "worth Rs 40 crore")),
                      site="ndtv.com", day=1)
    step, = more.new_steps
    assert step.record["new"] == ["number"] and step.surprise == 0
    assert not starts_search(step, world.config)


def test_two_companies_or_two_quarters_are_two_stories(world):
    def results(name, words):
        return event("corporate.results", "reported", words, fact(name), None, fact("quarterly results"))
    world.text("Mahindra & Mahindra published its quarterly results", results(
        "Mahindra & Mahindra", "published its quarterly results"))
    world.text("Maruti Suzuki has published its quarterly results too", results(
        "Maruti Suzuki", "has published its quarterly results"), day=1)
    world.text("Mahindra & Mahindra published quarterly results for the next quarter", results(
        "Mahindra & Mahindra", "published quarterly results for the next"), day=90)
    assert len(world.stories()) == 3
    assert not any("OPEN STORIES" in asked for asked in world.reader.asked)     # no request was needed


def test_an_unclear_case_is_put_to_the_model(world):
    world.text("The ministry has proposed a new rule on helmets", event(
        "policy.mandate", "idea", "has proposed a new rule", None, None, fact("rule on helmets")))
    world.reader.story = 1
    world.text("Draft norms for helmets and gloves are out for comment", event(
        "policy.mandate", "draft", "are out for comment", None, None,
        fact("norms for helmets and gloves", "helmets and gloves")), day=5)
    world.reader.story = 0
    world.text("A separate draft on helmets for schools is out for comment", event(
        "policy.mandate", "draft", "is out for comment", None, None,
        fact("draft on helmets for schools", "helmets for schools")), day=6)
    assert sorted(len(s.steps) for s in world.stories()) == [1, 2]
    asked = [a for a in world.reader.asked if "OPEN STORIES" in a]
    assert len(asked) == 2 and "has proposed a new rule" in asked[0]


@pytest.mark.parametrize("first, second, stage", [
    ("Lok Sabha", "Rajya Sabha", "passed_both_houses"), ("Rajya Sabha", "Lok Sabha", "passed_both_houses"),
    ("Lok Sabha", "Lok Sabha", None), ("Lok Sabha", "house", None)])
def test_the_second_house_completes_the_vote(world, first, second, stage):
    """Each text reports one house. Only the story knows about the other."""
    for day, house in enumerate((first, second)):
        world.text(f"The {house} has passed the {LAW} today, day {day}", law(
            "passed_one_house", f"The {house} has passed the {LAW}"), day=day)
    found = [s.stage for s in world.stories()[0].steps]
    assert found == ["passed_one_house"] + ([stage] if stage else [])


def test_an_unproven_vote_does_not_complete_the_other(world):
    world.text(f"Readers say the Lok Sabha has passed the {LAW} in parliament", law(
        "passed_one_house", f"the Lok Sabha has passed the {LAW}"), site="blog.example")
    world.text(f"The Rajya Sabha has passed the {LAW} today", law(
        "passed_one_house", f"The Rajya Sabha has passed the {LAW}"), day=1)
    assert "passed_both_houses" not in [s.stage for s in world.stories()[0].steps]


@pytest.mark.parametrize("name, same", [
    ("The Motor Vehicles (Example) Bill, 2026", True), ("Motor Vehicles (Sample) Bill", False)])
def test_a_full_name_joins_a_story_without_a_question(world, name, same):
    world.text(f"The {LAW} was introduced by the ministry", law("introduced", "was introduced by the"))
    world.text(f"{name} has passed one house", law("passed_one_house", "has passed one house", name), day=2)
    assert not same or not any("OPEN STORIES" in a for a in world.reader.asked)
    assert len(world.stories()) == (1 if same else 2)


def test_an_amendment_is_known_by_its_number(world):
    world.text("The Constitution (132nd Amendment) Bill was introduced", law(
        "introduced", "Bill was introduced", "Constitution (132nd Amendment) Bill"))
    world.text("The 132nd amendment, the seats law, has passed one house", law(
        "passed_one_house", "has passed one house", "132nd amendment"), day=1)
    world.text("The Constitution (133rd Amendment) Bill was introduced", law(
        "introduced", "(133rd Amendment) Bill was introduced", "Constitution (133rd Amendment) Bill"), day=2)
    assert [len(s.steps) for s in world.stories()] == [2, 1]
    assert sum("OPEN STORIES" in a for a in world.reader.asked) == 1       # only for the 133rd


@pytest.mark.parametrize("a, b, same", [
    ("the constitution 132nd amendment bill 2026", "constitution 132nd amendment bill", True),
    ("constitution 131st amendment bill", "constitution 132nd amendment bill", False),
    ("finance bill 2025", "finance bill 2026", False)])          # too short to be sure
def test_same_full_name(a, b, same):
    assert _same_name(a, b) == same


# ---------- EVT-5 and what is read at all ----------
def test_EVT_5_companies_we_do_not_follow_are_read_too(world):
    result = world.text("Nobody Widgets Ltd won a tender for the supply of pumps", event(
        "corporate.order_win", "agreed", "won a tender for the supply", fact("Nobody Widgets Ltd"),
        None, fact("supply of pumps")))
    assert result.read == 1 and len(result.new_steps) == 1


def test_other_subjects_cost_no_request(world):
    result = world.text("The home side scored late and the crowd sang all night")
    assert (result.skipped, result.read, world.reader.asked) == (1, 0, [])


def test_only_allowed_feeds_are_sent(world):
    world.intake["feeds"]["scrapes"]["send_to_ai"] = False
    result = world.text(f"The {LAW} was introduced by the ministry", feed="scrapes")
    assert (result.not_allowed, result.read, world.reader.asked) == (1, 0, [])
    del world.intake["feeds"]["json"]["send_to_ai"]            # missing means no
    assert world.text(f"The {LAW} has passed one house").not_allowed == 2


def test_a_copy_is_not_sent_but_counts_as_evidence(world):
    words = (f"The {LAW} has passed one house of parliament after a long debate. The bill asks makers of "
             "motor vehicles to fit a safety device in every new bus and truck from next April onwards.")
    world.text(words, law("passed_one_house", "has passed one house"), site="blog.example")
    result = world.text(words + " ", site="b.gov.in", day=1)
    assert (result.copies, result.read, len(world.reader.asked)) == (1, 0, 1)
    step, = world.stories()[0].steps
    assert [e["publisher"] for e in step.evidence] == ["blog.example", "b.gov.in"] and step.confirmed


def test_the_limit_leaves_the_rest_for_later_official_first(world):
    for n, site in enumerate(("blog.example", "thehindu.com", "a.gov.in")):
        world.text(f"The {LAW} was introduced by the ministry, version {n} of the news report",
                   law("introduced", "was introduced by the"), site=site, run=False)
    first = world.run(DAY, limit=1)
    assert (first.read, first.waiting) == (1, 2) and "version 2" in world.reader.asked[0]
    assert world.run(DAY).read == 2


def test_running_out_of_requests_loses_nothing(world):
    for n in range(3):
        world.text(f"Company number {n} won a contract to supply {n + 5} pumps", event(
            "corporate.order_win", "agreed", "won a contract to supply", fact(f"Company number {n}")), run=False)
    world.reader.fail_after = 1
    first = world.run(DAY)
    assert (first.read, first.waiting) == (1, 2) and "used up" in first.stopped
    world.reader.fail_after = None
    assert world.run(DAY).read == 2 and len(world.stories()) == 3


def test_a_long_text_is_read_in_part_and_says_so(world):
    world.book.reading["words_per_text"] = 100
    world.text(f"The {LAW} was introduced by the ministry. " + "More words of the bill follow. " * 60,
               law("introduced", "was introduced by the"), key="was introduced by")
    row, = world.db.query("SELECT detail FROM event_reading")
    assert "only the start" in row["detail"] and len(world.reader.asked[0].split()) < 120


def test_a_summary_alone_proves_nothing(world):
    world.text("Short… [+900 chars]", law("introduced", "was introduced by the"), title="T",
               description=f"The {LAW} was introduced by the ministry", key="was introduced by")
    assert not world.stories()[0].now.confirmed


# ---------- deletion ----------
def test_TXT_8_a_removed_text_leaves_no_words_in_the_events(world):
    world.text("My grandmother says Mahindra & Mahindra won an order for vans", event(
        "corporate.order_win", "agreed", "won an order for vans", fact("grandmother", "My grandmother"),
        None, fact("order for vans")), site="blog.example")
    world.text("My grandmother knows of a bill, order and tender", event("unknown", "unknown", "grandmother knows"),
               site="blog.example", day=1)
    for row in world.db.query("SELECT doc_id FROM event_reading"):
        remove(world.db, row["doc_id"], "deleted at the source")
    for table in ("event", "event_evidence", "event_review", "text_warning", "llm_call", "raw_document"):
        rows = repr([r for r in world.db.query(f"SELECT * FROM {table}")
                     if r.get("licence_tag") != "companies"])
        assert "grandmother" not in rows and "for vans" not in rows, table
    assert len(world.stories()[0].steps) == 1             # that something happened stays


def test_TXT_8_the_story_question_is_purged_too(world):
    """The question about stories repeats the start of older texts."""
    for day, words in enumerate(("My grandmother asked for a new rule on helmets, says the ministry",
                                 "Draft norms for helmets and gloves are out for comment")):
        world.text(words, event("policy.mandate", ("idea", "draft")[day], " ".join(words.split()[:4]), None,
                                None, fact("rule on helmets" if not day else "norms for helmets")), day=day)
    def questions():
        return repr(world.db.query("SELECT request FROM llm_call WHERE prompt_name = 'p12_story'"))
    assert "grandmother" in questions()
    old, = world.db.query("SELECT doc_id FROM raw_document WHERE body LIKE 'My grand%'")
    remove(world.db, old["doc_id"], "deleted at the source")
    assert "grandmother" not in questions()


# ---------- people ----------
def test_a_person_can_judge_the_events(world, tmp_path, capsys):
    world.text(f"The {LAW} was introduced by the ministry", law("introduced", "was introduced by the"))
    world.text(f"The {LAW} has passed one house", law("passed_one_house", "has passed one house"), day=2)
    when = DAY + timedelta(days=5)
    show_stories(world.db, world.book, world.version, when)
    shown = capsys.readouterr().out
    assert "passed_one_house, confirmed" in shown and "surprise +0.30" in shown
    path = tmp_path / "judge.csv"
    assert export_labels(world.db, world.book, world.version, when, path) == 2
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig", newline="")))
    assert rows[0]["stage"] == "passed_one_house" and rows[0]["publisher"] == "a.gov.in"
    assert rows[0]["stage_right"] == rows[0]["note"] == ""          # empty cells stay empty
    assert import_labels(world.db, path) == (0, 0)                  # nothing judged yet is not an error
    for row, answer in zip(rows, ("yes", "No")):
        row["stage_right"] = answer
    with path.open("w", encoding="utf-8", newline="") as file:
        sheet = csv.DictWriter(file, rows[0])
        sheet.writeheader()
        sheet.writerows(rows)
    assert import_labels(world.db, path) == (1, 2)
    path.write_text(path.read_text().replace("No", "maybe"))
    with pytest.raises(ValueError, match="row 3"):
        import_labels(world.db, path)

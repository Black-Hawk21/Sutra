"""Golden tests G11, G12, G14 and G16, and the tables of Section 8. The model's
answers are written by hand. Companies and figures are INVENTED unless stated."""
import copy

import numpy as np
import pytest
from conftest import COMPANIES, ist
from desk import MOTORS, Desk
from scipy.stats import spearmanr
from scripted import CLAIMS, ClaimReader, claim, gemini_claims

from sutra import try_claims
from sutra.core.text_core import reliability, revise, source_noise
from sutra.text.claims import Claim
from sutra.text.signal import text_signals

JULY, OCTOBER = ist(2026, 7, 30), ist(2026, 10, 28)


def grew(words, company=MOTORS, period="the September quarter", **more):
    return claim(f"revenue grew {words} from a year earlier", "sales", 1, words, "change", "up", measure="revenue",
                 period=period, company=company, **more)


def test_all_the_sample_checks_pass(db, config, book, lists):
    from sutra.llm import Client
    from sutra.text.run import run_claims
    intake, version = try_claims.prepare(db)
    result = run_claims(db, intake, config, book, lists, version, Client(db, config), ClaimReader(),
                        try_claims.END, now=lambda: try_claims.END)
    checks = list(try_claims.judge(db, version, result, lists))
    assert len(checks) == 15 and [c for c in checks if not c[1]] == []


@pytest.mark.parametrize("run, missing", [
    # First run: two checks failed, and two passed although the figures were wrong. The model
    # gave nothing for the rumour, and code cannot help that. The other text came later.
    ("gemini_claims_2026_12_23.json", {"the rumour is held apart",
                                       "Rs 640 crore is this year's figure and Rs 580 crore last year's"}),
    # Second run: the model left out what analysts had expected. Now code finds it.
    ("gemini_claims_2026_12_23_second.json", set())])
def test_what_the_real_model_said(db, config, book, lists, run, missing):
    """Gemini's own replies of 23 December 2026."""
    from sutra.llm import Client
    from sutra.text.run import run_claims
    intake, version = try_claims.prepare(db)
    result = run_claims(db, intake, config, book, lists, version, Client(db, config), ClaimReader(gemini_claims(run)),
                        try_claims.END, now=lambda: try_claims.END)
    wrong = {what for what, good, _ in try_claims.judge(db, version, result, lists) if not good}
    assert wrong == missing


def test_the_sample_checks_survive_a_less_careful_reader(book, lists, config, tmp_path, capsys):
    """Answers a model could well give: the wrong kind of change, no speaker, a rumour
    called a fact, guidance called a forecast."""
    answers = copy.deepcopy(CLAIMS)
    motors, parts = answers["the carmaker said on Wednesday"], answers["the company said on Friday"]
    for one in motors:
        one.update(speaker=None, expected_before=False)
    parts[0]["speaker"] = {"name": None, "organisation": None}
    parts[1]["number"].update(words="net loss of Rs 40 crore", moved="down")
    answers["a season of smiles"][1]["number"].update(kind="change", moved="down")
    for one in answers["sold 41,200"][1:]:
        one["number"]["measure"] = "revenue"
    answers["sold 41,200"][2]["part"] = "SUV segment"
    answers["in talks to sell"][0].update(speaker=None, modality="fact", quote=(
        "in talks to sell its plant in Example Nagar to a foreign rival, two people familiar with the matter said"))
    answers["Parts Limited informs"][0].update(modality="forecast", aspect="guidance",
                                               speaker={"name": None, "organisation": "Example Parts Limited"})
    assert try_claims.main(ClaimReader(answers), book, config, lists, tmp_path / "details.txt")


def test_the_live_check_says_what_went_wrong(monkeypatch, tmp_path, capsys, book, lists, config):
    monkeypatch.chdir(tmp_path)
    assert try_claims.main(ClaimReader(), book, config, lists)
    assert "15 of 15 right" in capsys.readouterr().out
    page = (tmp_path / "try-claims.txt").read_text(encoding="utf-8")
    assert "expected +12%" in page and "=== scripted-reader: Example Motors beats forecasts" in page
    wrong = {**CLAIMS, "to close at Rs 812": [claim("rose 4% on Tuesday", "shares", 1)]}
    assert not try_claims.main(ClaimReader(wrong), book, config, lists)
    out = capsys.readouterr().out
    assert "WRONG  a text that only repeats a share price" in out and "14 of 15 right" in out
    assert not try_claims.main(ClaimReader(fail_after=3), book, config, lists)
    assert "it stopped early" in capsys.readouterr().out


# ---------- G11: the same words, different meaning ----------
@pytest.mark.parametrize("expected, sign", [("10%", 1), ("18%", -1)])
def test_G11_sales_grew_15_percent(desk, expected, sign):
    desk.tell(f"Example Motors: revenue grew {expected} from a year earlier in the quarter ended 30 June 2026.",
              JULY, [grew(expected, period="the quarter ended 30 June 2026")], site="exchange.example")
    desk.tell("At Example Motors revenue grew 15% from a year earlier in the September quarter.", OCTOBER,
              [grew("15%")])
    got, = desk.claims(value=15.0)
    assert np.sign(got["revision"]) == sign and np.sign(got["surprise"]) == sign
    assert got["quote"] == "revenue grew 15% from a year earlier"          # word for word the same
    signal = text_signals(desk.db, desk.lists, desk.config, desk.version, OCTOBER)[MOTORS]
    assert np.sign(signal.revisions["sales"]) == sign


# ---------- G12: the Fortuner jokes of Section 16 ----------
def test_G12_jokes_change_attention_and_awareness_and_no_belief(db, config, book, lists):
    desk = Desk(db, config, book, lists, COMPANIES)
    maker = "company:toyota-kirloskar"
    for day in range(1, 13):                                             # an ordinary week or two
        if day % 3 == 0:
            desk.tell(f"Note {day}: the Toyota Fortuner SUV has a diesel engine.", ist(2026, 12, day), site="blog.example")
    today = ist(2026, 12, 17)
    quiet = text_signals(db, lists, config, desk.version, today).get(maker)
    assert quiet is None
    posts = ["Delimitation passed. Fortuner dealers are the real winners today, lol. More SUVs for more netas!",
             "850 MPs means 850 new Fortuner SUVs, obviously. Where is my commission?",
             "Breaking: Lok Sabha to be renamed Toyota Fortuner parking lot. Every SUV needs a seat too."]
    for i, post in enumerate(posts):
        desk.file(post, today, [claim(post.split(".")[0], "sales", 2, modality="joke", basis="none", company=maker)],
                  site=f"social{i}.example")
    desk.read(today)
    jokes = desk.claims(modality="joke")
    assert len(jokes) == 3 and {c["effect"] for c in jokes} == {"attention"}
    assert db.query("SELECT * FROM belief") == []
    loud = text_signals(db, lists, config, desk.version, today)[maker]
    assert loud.attention > 3 and loud.texts == 3
    assert loud.awareness == pytest.approx(1 - np.exp(-0.7 * 3))          # equation 5: three separate voices
    assert loud.revisions == {} and loud.mean is None


# ---------- G14: ten copies ----------
def test_G14_ten_copies_give_the_same_belief_as_one(desk):
    said = ("(ENA) At Example Motors revenue grew 15% from a year earlier in the September quarter, helped by the "
            "festive season and by two new models that went on sale in July. The company will open forty showrooms.")
    desk.tell(said, OCTOBER, [grew("15%")])
    once = desk.belief("revenue, growth", "FY2027-Q2", when=ist(2026, 11, 1))
    for i in range(9):
        desk.tell(said + f" Copy {i}.", ist(2026, 10, 29, 9 + i), [grew("15%")], site="herald.example")
    assert desk.belief("revenue, growth", "FY2027-Q2", when=ist(2026, 11, 1)) == once
    assert len(desk.asked) == 1                                           # and one request


def test_G14_copies_are_ignored_even_when_each_is_read_in_full(desk):
    """The same through the ledger alone: ten claims, one origin."""
    desk.tell("Example Motors: revenue grew 10% from a year earlier in the quarter ended 30 June 2026.", JULY,
              [grew("10%", period="the quarter ended 30 June 2026")], site="exchange.example")
    desk.tell("At Example Motors revenue grew 15% from a year earlier in the September quarter.", OCTOBER,
              [grew("15%")])
    ledger, first = desk.ledger(), desk.belief("revenue, growth", "FY2027-Q2", when=ist(2026, 11, 1))
    row, = desk.claims(value=15.0)
    doc = dict(doc_id=row["doc_id"], origin_id=row["origin_id"], publisher="herald.example", source_tier="news",
               available_at=ist(2026, 10, 30))
    fields = {f: row[f] for f in Claim.__dataclass_fields__ if f != "marks"}
    copy = Claim(**{**fields, "speaker_key": "outlet:herald.example", "value": 16.0})
    assert ledger.apply("copy", copy, doc).reason == "ORIGIN_ALREADY_USED"
    assert desk.belief("revenue, growth", "FY2027-Q2", when=ist(2026, 11, 1)) == first
    # A separate origin does move it.
    moved = ledger.apply(row["claim_id"], copy, {**doc, "origin_id": "another"})
    assert moved.kind == "moved" and 0 < moved.revision < 1


# ---------- G16: the quoted speaker ----------
def test_G16_a_bearish_analyst_in_a_cheerful_article(desk):
    text = ("What a season for Example Motors! Showrooms were packed and dealers danced. \"The operating margin will "
            "fall to 9% in the March quarter,\" said Ravi Kumar of Sample Securities. The sweets were excellent.")
    desk.tell(text, OCTOBER, [
        claim("Showrooms were packed", "sales", 1),
        claim("The operating margin will fall to 9% in the March quarter", "margin", -2, "9%",
              measure="operating margin", period="the March quarter", modality="forecast",
              speaker=("Ravi Kumar", "Sample Securities"))])
    bad, = desk.claims(aspect="margin")
    assert (bad["speaker_key"], bad["speaker"]) == ("house:sample securities", "Ravi Kumar, Sample Securities")
    assert (bad["modality"], bad["lean"], bad["outlet"]) == ("forecast", -2, "daily.example")
    good, = desk.claims(aspect="sales")
    assert good["speaker_key"] == "outlet:daily.example" and good["lean"] == 1


# ---------- Table 11: belief revisions find the surprise, tone does not ----------
def test_table_11_what_was_foreseen_misleads_tone_and_not_the_belief():
    """A world like the one described under Table 11. The paper does not give the
    figures it used, so the pattern is tested here, and not its numbers."""
    def compare(foreseen):
        rng = np.random.default_rng(1)
        truth, scores = [], []
        for _ in range(3000):
            expected, surprise = rng.normal(0, foreseen), rng.normal()
            result = expected + surprise
            articles = [(o, result + rng.normal(0, 1.0 if o < 2 else 2.5)) for o in range(4) if rng.random() < 0.75]
            if not articles:
                continue
            copies = [a for a in articles for _ in range(1 if a[0] < 2 else rng.integers(1, 8))]
            noise = lambda o: source_noise(1.0, reliability(995, 1000) if o < 2 else reliability(125, 200))
            belief = revise(expected, 1.0, [(0, o, z, noise(o)) for o, z in copies])
            truth.append(surprise)
            scores.append([np.mean([z for _, z in copies]), np.mean([z for _, z in articles]), belief["revision"]])
        return [spearmanr(truth, s)[0] for s in np.array(scores).T]
    table = np.array([compare(f) for f in (0, 0.5, 1, 2)])
    copies, articles, belief = table.T
    assert (copies < articles).all() and (articles < belief).all()
    assert (np.diff(copies) < 0).all() and copies[-1] < 0.75 * copies[0]     # tone gets worse and worse
    assert np.ptp(belief) < 0.01                                             # the belief does not care

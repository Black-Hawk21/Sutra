"""Stands in for the model on the sample texts. The answers were written by hand to
be what a careful reader would say. No model was called."""
import json
from pathlib import Path

from sutra.llm import Completion


def fact(value, quote=None):
    return {"value": value, "quote": quote or value}


def event(kind, stage, quote, actor=None, action=None, object=None, background=False, places=(), parties=(),
          happened_on=None, effective_from=None, quantities=()):
    return {"class": kind, "stage": stage, "quote": quote, "background": background,
            "actor": actor, "action": action, "object": object, "parties": list(parties),
            "places": list(places),
            "happened_on": happened_on, "effective_from": effective_from,
            "quantities": [{"name": n, "words": w, "quote": q} for n, w, q in quantities]}


OLD = fact("Constitution (131st Amendment) Bill, 2026", "Constitution (131st Amendment) Bill")
BILL = fact("Constitution (132nd Amendment) Bill, 2026", "Constitution (132nd Amendment) Bill")
MORE = fact("raise the number of seats", "number of seats")
SUVS = fact("order for 1,200 SUVs for district offices of Example Pradesh", "1,200 SUVs")

ANSWERS = {                      # part of the text: the events in it
    "298 votes in favour": [event("policy.seats", "failed", "The Bill was not passed", None, MORE, OLD,
                                  quantities=[("votes in favour", "298", "298 votes in favour")])],
    "introduced in the Lok Sabha today": [event(
        "policy.seats", "introduced", "was introduced in the Lok Sabha today", None, MORE, BILL,
        quantities=[("rise in seats", "50 per cent", "by 50 per cent")])],
    "363 votes in favour": [event(
        "policy.seats", "passed_one_house", "The Lok Sabha today passed the Constitution (132nd Amendment) "
        "Bill, 2026", fact("Lok Sabha"), MORE, BILL)],
    "Eight months after": [
        event("policy.seats", "passed_one_house", "cleared the lower house on Tuesday evening", None,
              fact("add seats"), BILL),
        event("policy.seats", "failed", "had failed in April", None, fact("add seats"), OLD,
              background=True)],
    "177 votes in favour": [event(
        "policy.seats", "passed_both_houses", "Both Houses have now passed the Bill",
        fact("Rajya Sabha"), MORE, BILL)],
    "assent of the President": [event(
        "policy.seats", "notified", "received the assent of the President today", fact("President"), MORE,
        fact("Constitution (107th Amendment) Act, 2026"))],
    "has submitted a bid": [event(
        "corporate.order_win", "proposed", "has submitted a bid to supply 1,200 SUVs",
        fact("Example Motors"), fact("bid to supply"), SUVS)],
    "has won the order": [event(
        "corporate.order_win", "agreed", "has won the order to supply 1,200 SUVs", fact("Example Motors"),
        fact("won the order", "won the order"), SUVS,
        quantities=[("order value", "Rs 155 crore", "worth Rs 155 crore")])],
    "has awarded its contract": [event(
        "corporate.order_win", "agreed", "has awarded its contract for 1,200 SUVs",
        fact("transport department of Example Pradesh"), fact("awarded its contract"),
        fact("order for 1,200 SUVs for district offices of Example Pradesh", "contract for 1,200 SUVs"),
        parties=[fact("Example Motors", "to Example Motors")],
        quantities=[("price", "155 crore rupees", "a price of about 155 crore rupees")])],
    "a second plant": [event(
        "corporate.capacity", "rumoured", "plans to build a second plant in Example Nagar",
        fact("Example Parts"), fact("build", "plans to build"), fact("second plant in Example Nagar"),
        quantities=[("cost", "Rs 900 crore", "at a cost of Rs 900 crore")])],
    "to the moon": [],
    "तीसरी तिमाही": [event(
        "corporate.results", "reported", "तीसरी तिमाही के नतीजे घोषित किए", fact("Example Motors"),
        fact("announced results", "नतीजे घोषित किए"), fact("third quarter results", "तीसरी तिमाही के नतीजे"),
        quantities=[("sales growth", "15%", "बिक्री 15% बढ़कर")])]}


def one_law(data):
    """All texts about the seats law belong to the first story listed."""
    return int("policy.seats" in data.split("OPEN STORIES")[0])


class Reader:
    """Answers questions about events, and about which story one belongs to."""
    model, thinking_room = "scripted-reader", 0

    def __init__(self, answers=ANSWERS, story=one_law, fail_after=None):
        self.answers, self.story, self.asked = answers, story, []
        self.fail_after = fail_after

    def complete(self, instructions, data, *, schema, temperature, max_tokens):
        if self.fail_after is not None and len(self.asked) >= self.fail_after:
            from sutra.llm import ModelError
            raise ModelError("today's free requests are used up")
        self.asked.append(data)
        if "story" in schema["properties"]:
            pick = self.story(data) if callable(self.story) else self.story
            return Completion(json.dumps({"story": pick}), 100, 5)
        found = [events for part, events in self.answers.items() if part in data]
        assert len(found) == 1, f"{len(found)} scripted answers for {data[:200]}"
        return Completion(json.dumps({"events": found[0]}, ensure_ascii=False), 1000, 200)


# How the real model answered on 23 December 2026, as far as its results show: only
# the names of the bills, and "one house" for the second house as well.
LOK, RAJYA = fact("Lok Sabha"), fact("Rajya Sabha")
PLAIN = {**ANSWERS,
    "298 votes in favour": [event("policy.seats", "failed", "The Bill was not passed", LOK,
                                  fact("put to the vote"), OLD)],
    "introduced in the Lok Sabha today": [event(
        "policy.seats", "introduced", "was introduced in the Lok Sabha today", None, fact("introduced"),
        fact("The Constitution (132nd Amendment) Bill, 2026"))],
    "363 votes in favour": [event(
        "policy.seats", "passed_one_house", "The Lok Sabha today passed the Constitution (132nd Amendment) "
        "Bill, 2026", LOK, fact("passed"), BILL, quantities=[("ayes", "363", "363 votes in favour")])],
    "Eight months after": [
        event("policy.seats", "passed_one_house", "cleared the lower house on Tuesday evening",
              fact("lower house"), fact("cleared"), BILL),
        event("policy.seats", "failed", "had failed in April", None, fact("failed"), OLD,
              background=True)],
    "177 votes in favour": [event(
        "policy.seats", "passed_one_house", "The Rajya Sabha today passed the Constitution (132nd "
        "Amendment) Bill, 2026", RAJYA, fact("passed"), BILL,
        quantities=[("ayes", "177", "177 votes in favour")])],
    "assent of the President": [event(
        "policy.seats", "notified", "received the assent of the President today", fact("President"),
        fact("assent"), BILL)]}


def same_purpose(data):
    """Links two laws only when the text shows that both do the same thing."""
    new, _, old = data.partition("OPEN STORIES")
    entries = old.split("\n")[1:]
    if "seats" not in new.replace("policy.seats", ""):
        return 0
    return next((i for i, e in enumerate(entries, 1) if "seats" in e.replace("policy.seats", "")), 0)


# ---------- claims ----------
def claim(quote, aspect, level=0, number=None, kind="size", moved=None, against="year_ago", measure=None,
          period=None, modality="fact", basis="fundamental", speaker=None, part=None, before=False,
          company="company:example-motors"):
    """number: its words. speaker: (name, organisation)."""
    return {"company": company, "aspect": aspect, "part": part, "level": level, "period": period,
            "number": number and {"measure": measure, "words": number, "kind": kind, "moved": moved,
                                  "compared_with": against},
            "modality": modality, "basis": basis,
            "speaker": speaker and {"name": speaker[0], "organisation": speaker[1]},
            "expected_before": before, "quote": quote}


PARTS = "company:example-parts"
CLAIMS = {                       # part of the text: the claims in it
    "Motors Limited informs": [
        claim("Revenue grew 10% from a year earlier", "sales", 1, "10%", "change", "up", measure="revenue",
              period="the quarter ended 30 June 2026"),
        claim("Revenue grew 10% from a year earlier to Rs 2,100 crore", "sales", 1, "Rs 2,100 crore",
              measure="revenue", period="the quarter ended 30 June 2026"),
        claim("The operating margin was 11.0%", "margin", 0, "11.0%", measure="operating margin",
              period="the quarter ended 30 June 2026")],
    "Parts Limited informs": [
        claim("it expects its revenue to grow 18% from a year earlier", "sales", 1, "18%", "change", "up",
              measure="revenue", period="the September quarter", modality="guidance", company=PARTS)],
    "sells brake parts": [
        claim("was Rs 640 crore in the June quarter", "sales", 1, "Rs 640 crore", measure="revenue",
              period="the June quarter", company=PARTS),
        claim("against Rs 580 crore a year earlier", "sales", 0, "Rs 580 crore", measure="revenue",
              period="a year earlier", company=PARTS)],
    "the carmaker said on Wednesday": [
        claim("revenue grew 15% from a year earlier in the September quarter", "sales", 1, "15%", "change", "up",
              measure="revenue", period="the September quarter", speaker=(None, "the carmaker")),
        claim("Analysts had expected a rise of 12%", "sales", 0, "12%", "change", "up", measure="revenue",
              period="the September quarter", modality="forecast", speaker=("Analysts", None), before=True),
        claim("The operating margin improved by 120 basis points", "margin", 1, "120 basis points", "change", "up",
              measure="operating margin", period="the September quarter"),
        claim("improved by 120 basis points from a year earlier to 12.2%", "margin", 1, "12.2%",
              measure="operating margin", period="the September quarter")],
    "the company said on Friday": [
        claim("revenue grew 15% from a year earlier", "sales", 1, "15%", "change", "up", measure="revenue",
              period="the September quarter", speaker=(None, "the company"), company=PARTS),
        claim("a net loss of Rs 40 crore for the quarter", "profit", -2, "Rs 40 crore", measure="net profit",
              period="the September quarter", company=PARTS)],
    "repaid loans": [
        claim("The debt of the company now stands at Rs 900 crore", "debt and cash", 1, "Rs 900 crore",
              measure="debt", speaker=("Asha Verma", "Example Motors"))],
    "a season of smiles": [
        claim("Showrooms were packed", "sales", 1),
        claim("The operating margin of Example Motors will fall to 10% in the March quarter", "margin", -1, "10%",
              measure="operating margin", period="the March quarter", modality="forecast",
              speaker=("Ravi Kumar", "Sample Securities"))],
    "sold 41,200": [
        claim("sold 41,200 vehicles in November 2026", "sales", 0, "41,200", measure="units sold", period="November 2026"),
        claim("up 6% from a year earlier", "sales", 1, "6%", "change", "up", measure="units sold", period="November 2026"),
        claim("Sales of SUVs rose 30% from a year earlier", "sales", 1, "30%", "change", "up", measure="units sold",
              period="November 2026", part="SUVs")],
    "in talks to sell": [
        claim("is in talks to sell its plant in Example Nagar", "capacity", 0, modality="rumour",
              speaker=("two people familiar with the matter", None), company=PARTS)],
    "to close at Rs 812": [],
    "More politicians": [
        claim("The Example Motors order book goes to the moon", "orders", 2, modality="joke", basis="none")],
    "mast hai": [
        claim("Example Motors ke results mast hai", "profit", 1), claim("par margin gira", "margin", -1)],
    "नवंबर": [
        claim("नवंबर में उसकी बिक्री पिछले साल के मुकाबले 12% घटी", "sales", -1, "12%",
              "change", "down", measure="revenue", period="नवंबर", company=PARTS)],
}


class ClaimReader(Reader):
    """Answers questions about claims. A masked text gets the same claims back, with
    the quotes taken from the text it is shown."""

    def __init__(self, claims=CLAIMS, masked=None, **more):
        super().__init__(**more)
        self.claims, self.masked, self.hidden = claims, masked, []

    def complete(self, instructions, data, *, schema, temperature, max_tokens):
        if "claims" not in schema["properties"]:
            return super().complete(instructions, data, schema=schema, temperature=temperature, max_tokens=max_tokens)
        if self.fail_after is not None and len(self.asked) >= self.fail_after:
            from sutra.llm import ModelError
            raise ModelError("today's free requests are used up")
        if "a day not given" in instructions:            # the masking audit
            self.hidden.append((instructions, data))
            return Completion(json.dumps({"claims": self.masked(data) if self.masked else []}), 100, 5)
        self.asked.append(data)
        allowed = schema["properties"]["claims"]["items"]["properties"]["company"]["enum"]
        found = [c for part, claims in self.claims.items() if part in data for c in claims if c["company"] in allowed]
        return Completion(json.dumps({"claims": found}, ensure_ascii=False), 100, 50)


def gemini_claims(run="gemini_claims_2026_12_23.json"):
    """What the real model answered about the sample texts, by the start of each text."""
    here = Path(__file__).parent
    texts = json.loads((here.parent / "examples/claims/texts.json").read_text(encoding="utf-8"))
    said = json.loads((here / "fixtures" / run).read_text(encoding="utf-8"))["answers"]
    return {t["body"][:60]: said[t["title"]] for t in texts if t["title"] in said}


# ---------- the map of links ----------
def link(src, rel, dst, quote, number=None, means=None, out_of=None, holds="now", more=None):
    """src and dst: (name, kind)."""
    return {"src": {"name": src[0], "kind": src[1]}, "rel": rel, "dst": {"name": dst[0], "kind": dst[1]},
            "number": number and {"words": number, "out_of": out_of, "means": means}, "holds": holds, "more": more,
            "quote": quote}


def line(field, name, quote, share=None, share_of="other", relation=None):
    return {"field": field, "name": name, "share": share, "share_of": share_of, "relation": relation, "quote": quote}


def _suvs(count, car):
    return link(("members of the Lok Sabha", "group"), "OWNS", (car, "product"),
                f"{count} of 538 members of the Lok Sabha" + (" declared that they own a " if count == "132" else " own a ") + car,
                count, "members", "538")


PARTS_FIRM, MOTORS_FIRM = ("Example Parts", "company"), ("Example Motors", "company")
SCORPIO = ("Mahindra Scorpio", "product")
LINKS = {                        # part of the text: the links in it
    "road ministry today": [link(("safety norm", "policy"), "REQUIRES", ("airbags", "product"),
                                 "The safety norm makes six airbags compulsory in every new SUV")],
    "brake systems": [link(PARTS_FIRM, "SUPPLIES", MOTORS_FIRM, "Example Parts supplies brake systems to Example Motors, which "
                           "takes 40% of everything the firm sells", "40%", "sales")],
    "first lorries": [link(PARTS_FIRM, "SUPPLIES", MOTORS_FIRM, "Example Parts supplies Example Motors with brakes")],
    "looks abroad": [], "plans to buy aluminium": [link(PARTS_FIRM, "USES_INPUT", ("aluminium", "input"),
                                                        "Example Parts plans to buy aluminium", holds="planned")],
    "moved together": [],
    "no longer uses": [link(MOTORS_FIRM, "USES_INPUT", ("natural rubber", "input"),
                            "it no longer uses natural rubber in its vehicles", holds="ended")],
    "have been counted": [_suvs("132", "Toyota Innova"), _suvs("71", "Toyota Fortuner"), _suvs("65", "Mahindra Scorpio")],
    "The white SUV": [link(("MPs", "group"), "OWNS", ("Toyota Fortuner", "product"), "Only 71 of 538 MPs own a Toyota Fortuner",
                           "71", "members", "538")],
    "national bird": [],
    "bought 123": [link(("government of Tamil Nadu", "body"), "BUYS", SCORPIO, "The government of Tamil Nadu bought 123 Mahindra "
                        "Scorpio SUVs for Rs 15.86 crore", "123", "units"),
                   link(("MLAs", "group"), "SUPPLIED_WITH", SCORPIO, "the Mahindra Scorpio SUVs were handed over to the MLAs")],
    "अपनी गाड़ियों": [link(MOTORS_FIRM, "USES_INPUT", ("स्टील", "input"), "Example Motors अपनी गाड़ियों के लिए हर महीने स्टील खरीदती है")],
}
CARDS = {
    "Who buys from us": {"lines": [
        line("product", "SUVs", "SUVs brought in 62% of revenue", "62%", "sales"),
        line("product", "tractors", "tractors 24% of revenue", "24%", "sales"),
        line("product", "vehicle parts", "vehicle parts 14% of revenue", "14%", "sales"),
        line("customer", "Retail customers", "Retail customers bought 71% of what we sold by value", "71%", "sales"),
        line("customer", "Exports", "Exports made up 9% of sales", "9%", "sales"),
        line("input", "Steel", "Steel made up 11% of total cost", "11%", "costs"),
        line("input", "aluminium", "aluminium 4% of total cost", "4%", "costs"),
        line("input", "natural rubber", "We also buy natural rubber for tyres and seals"),
        line("plant", "Maharashtra", "The second plant, in Maharashtra, makes tractors"),
        line("price", "vehicles", "The average selling price of our vehicles was Rs 13.1 lakh", "Rs 13.1 lakh"),
        line("margin", "vehicles", "The contribution margin of our vehicles ranged from 14% to 22%", "14% to 22%"),
        line("rule", "Emission norms", "Emission norms limit what our diesel engines may give off", relation="RESTRICTS"),
        line("risk", "fuel prices", "A long rise in fuel prices is a risk to our sales")],
        "outside_changes": [{"change": "a good monsoon", "line": 2, "pushes": "up"},
                            {"change": "a duty on imported steel", "line": 6, "pushes": "up"},
                            {"change": "dearer diesel", "line": 13, "pushes": "up"}]}}


class GraphReader(ClaimReader):
    """Answers questions about links and cards too."""

    def __init__(self, links=LINKS, cards=CARDS, ideas=(), **more):
        super().__init__(**more)
        self.links_in, self.cards_in, self.ideas = links, cards, list(ideas)

    def complete(self, instructions, data, *, schema, temperature, max_tokens):
        wanted = set(schema["properties"])
        if not wanted & {"links", "lines"}:
            return super().complete(instructions, data, schema=schema, temperature=temperature, max_tokens=max_tokens)
        if self.fail_after is not None and len(self.asked) >= self.fail_after:
            from sutra.llm import ModelError
            raise ModelError("today's free requests are used up")
        self.asked.append(data or instructions)
        if "lines" in wanted:
            found = next((card for part, card in self.cards_in.items() if part in data), {"lines": [], "outside_changes": []})
        elif "<document" not in data:
            found = {"links": self.ideas}
        else:
            found = {"links": next((links for part, links in self.links_in.items() if part in data), [])}
        return Completion(json.dumps(found, ensure_ascii=False), 100, 50)

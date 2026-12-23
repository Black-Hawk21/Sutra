"""Stands in for the model on the sample texts. The answers were written by hand to
be what a careful reader would say. No model was called."""
import json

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

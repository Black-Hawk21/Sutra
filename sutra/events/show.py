"""Shows stories to a person, and the sheet for judging them by hand."""

from .. import clock
from ..clean.run import documents
from ..sheets import read_sheet, write_sheet
from .novelty import load_stories

COLUMNS = ["event_id", "day", "class", "stage", "summary", "quote", "publisher", "url",
           "stage_right", "note"]


def story_line(story):
    step = story.now
    proof = "confirmed" if step.confirmed else "NOT CONFIRMED"
    day = step.available_at.astimezone(clock.IST)
    return f"{day:%d %b %Y}  {step.kind}, {step.stage}, {proof}: {step.record['summary'][:110]}"


def show_stories(db, book, version, as_of, limit=20):
    stories = sorted(load_stories(db, book, version, as_of).values(),
                     key=lambda s: s.steps[-1].available_at, reverse=True)
    for story in stories[:limit]:
        print(story_line(story))
        for step in story.steps:
            day = step.available_at.astimezone(clock.IST)
            kind = ("recalled" if step.record["background"] else
                    f"surprise {step.surprise:+.2f}" if "stage" in step.record["new"] else "new number")
            who = ", ".join(sorted({e["publisher"] for e in step.evidence}))
            print(f"    {day:%d %b}  {step.stage:<19}{kind:<16}{who}")
            print(f"            \"{step.record['quote'][:150]}\"")
    print(f"{len(stories)} stories" + (f", the newest {limit} shown" if len(stories) > limit else ""))


def export_labels(db, book, version, as_of, path, count=100):
    """A sheet of the newest steps for a person to judge. Returns how many."""
    docs = {d["doc_id"]: d for d in documents(db, version, as_of)}
    steps = [step for story in load_stories(db, book, version, as_of).values()
             for step in story.steps if "stage" in step.record["new"]]
    steps.sort(key=lambda s: (s.available_at, s.event_id), reverse=True)
    rows = []
    for step in steps[:count]:
        doc = docs.get(step.record["doc_id"], {})
        rows.append([step.event_id, f"{step.available_at.astimezone(clock.IST):%Y-%m-%d}", step.kind, step.stage,
                     step.record["summary"], step.record["quote"], doc.get("publisher", ""), doc.get("url") or "",
                     "", ""])
    write_sheet(path, COLUMNS, rows)
    return min(len(steps), count)


def import_labels(db, path, now=clock.now):
    """Reads the filled sheet. Returns (right, judged)."""
    right = judged = 0
    moment = now()
    with db.transaction():
        for number, row in read_sheet(path):
            answer = row["stage_right"].lower()
            if not answer:
                continue
            if answer not in ("yes", "y", "no", "n"):
                raise ValueError(f"row {number}: write yes or no under stage_right, not {answer!r}")
            good = answer.startswith("y")
            db.insert("event_label", event_id=row["event_id"], labelled_at=moment,
                      stage_right=good, note=row["note"])
            right, judged = right + good, judged + 1
    return right, judged

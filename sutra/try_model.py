"""Checks a key and a model with three INVENTED sentences that look almost the
same to ordinary code: won, lost, may bid. Nothing is stored."""
from .config import load_config
from .db import Database
from .llm import Client, InvalidReply, ModelError, load_model

SCHEMA = {"type": "object", "additionalProperties": False, "required": ["verdict", "quote"],
          "properties": {"verdict": {"type": "string",
                                     "enum": ["supports", "contradicts", "unrelated"]},
                         "quote": {"type": "string"}}}
CLAIM = "Example Motors has won the state's order for 1,200 vehicles."
# "Expected to bid" can fairly be read two ways: it says nothing about winning, or it
# shows that the order is not won yet. The one mistake is to call it support.
CASES = [("The state has given Example Motors its order for 1,200 vehicles.", {"supports"}),
         ("Example Motors lost the state's order for 1,200 vehicles to a rival.", {"contradicts"}),
         ("Example Motors is expected to bid for the state's order for 1,200 vehicles next "
          "month.", {"unrelated", "contradicts"})]


def main(job, model=None):
    """Returns True when the model answered all three correctly."""
    db = Database()
    db.create_schema()
    right = 0
    try:
        model = model or load_model(job)
        client = Client(db, load_config())
        print(f"asking {model.model} ({job})")
        for text, expected in CASES:
            got = client.ask(model, "p4_judge", SCHEMA, inputs={"claim": CLAIM},
                             documents={"doc_id": "invented", "passage": text}, max_tokens=500)
            good = got["verdict"] in expected and got["quote"] in text
            right += good
            print(f"  {'right' if good else 'WRONG'}  {got['verdict']:<12}{text}")
    except (ModelError, InvalidReply) as problem:
        print(f"it did not work: {problem}")
        return False
    print(f"the connection works. {right} of {len(CASES)} right, "
          f"{client.tokens_today()} tokens used")
    return right == len(CASES)

"""Rebuilds llm_replay_SYNTHETIC.jsonl after a prompt or schema change.
The reply is made up. No model was called.   python tests/fixtures/make_llm_replay.py"""
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path[:0] = [str(HERE.parents[1]), str(HERE.parent), str(HERE.parent / "unit")]

from test_llm_client import FIXTURE, GOOD, NOW, QUESTION, Scripted  # noqa: E402

from sutra.config import load_config  # noqa: E402
from sutra.db import Database  # noqa: E402
from sutra.llm import Client  # noqa: E402

db = Database()
db.create_schema()
client = Client(db, load_config(), now=lambda: NOW)
client.ask(Scripted(GOOD), **QUESTION)
db.query("UPDATE llm_call SET seconds = 0")
client.export_calls(FIXTURE)

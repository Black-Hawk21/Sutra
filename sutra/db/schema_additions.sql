-- Additions to the design in Appendix B. The two files copied from the paper
-- stay unchanged. Reasons: docs/PAPER_ISSUES.md and docs/DECISIONS.md.

-- Closing an edge. The paper sets edge.valid_to in place, which rewrites the
-- past: a rerun of an earlier day would see a closure nobody knew about then.
-- Insert a row here instead. edge.valid_to is for an end date already known
-- when the edge was first written.
CREATE TABLE edge_closure (
  edge_id       TEXT NOT NULL REFERENCES edge(edge_id),
  valid_to      DATE NOT NULL,             -- true in the world until
  known_from    TIMESTAMPTZ NOT NULL,      -- when WE learned it had ended
  reason        TEXT NOT NULL,
  PRIMARY KEY (edge_id, known_from)
);

-- Two rows with the same parent would split the hash chain in two.
CREATE UNIQUE INDEX prediction_prev_hash ON prediction (prev_hash);

-- The settings behind each prediction, stored once per version (RTR-2).
CREATE TABLE config_used (
  config_sha256 TEXT PRIMARY KEY,
  body          TEXT NOT NULL
);

-- Every model request and reply (ARC-2, Section 22.2).
CREATE TABLE llm_call (
  call_key       TEXT NOT NULL,            -- sha256 of everything that was asked
  attempt        INTEGER NOT NULL,         -- 1, or 2 after a rejected reply
  prompt_name    TEXT NOT NULL,
  prompt_version INTEGER NOT NULL,
  model          TEXT NOT NULL,
  sample         INTEGER NOT NULL,
  doc_ids        TEXT NOT NULL,            -- JSON list: finds calls to purge (TXT-8)
  request        TEXT NOT NULL,
  reply          TEXT NOT NULL,            -- exactly as received
  error          TEXT,                     -- why the reply was rejected
  tokens_in      INTEGER NOT NULL,
  tokens_out     INTEGER NOT NULL,
  cost_usd       DOUBLE PRECISION,         -- NULL when the price is unknown
  seconds        DOUBLE PRECISION NOT NULL,
  called_at      TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (call_key, attempt)
);

-- Phase 5: the map of links and the company cards. The tables "edge" and
-- "edge_evidence" are the paper's (schema.sql). One link may have several rows in
-- "edge": each strength that was ever stated is a row of its own, because a strength
-- that is changed in place would rewrite the past.

CREATE TABLE node_name (                   -- names found in texts. The common ones are in graph.yaml
  entity_id     TEXT NOT NULL REFERENCES entity(entity_id),
  name          TEXT NOT NULL,             -- plain spelling: small letters, no plural s
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (entity_id, name)
);

CREATE TABLE node_merge (                  -- two nodes that turned out to be one (KG-4)
  from_id       TEXT NOT NULL REFERENCES entity(entity_id),
  into_id       TEXT NOT NULL REFERENCES entity(entity_id),
  known_from    TIMESTAMPTZ NOT NULL,
  reason        TEXT NOT NULL,
  PRIMARY KEY (from_id)
);

CREATE TABLE edge_made (                   -- where an edge came from
  edge_id       TEXT PRIMARY KEY REFERENCES edge(edge_id),
  made_at       TIMESTAMPTZ NOT NULL,      -- an idea has no evidence, so it needs its own date
  maker         TEXT NOT NULL,             -- model and prompt version
  why           TEXT NOT NULL              -- the mechanism, for an idea
);

CREATE TABLE edge_number (                 -- other figures that a text gives about a link
  edge_id       TEXT NOT NULL REFERENCES edge(edge_id),
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  words         TEXT NOT NULL,             -- as written
  value         DOUBLE PRECISION NOT NULL,
  unit          TEXT NOT NULL,             -- INR, number, percent ...
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (edge_id, doc_id, words)
);

CREATE TABLE graph_reading (               -- one row per text and kind of reading
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  kind          TEXT NOT NULL CHECK (kind IN ('links','card')),
  status        TEXT NOT NULL CHECK (status IN ('read','copy','no_links','failed')),
  read_at       TIMESTAMPTZ NOT NULL,
  reader        TEXT,
  found         INTEGER NOT NULL,
  dropped       INTEGER NOT NULL,          -- no quote, or a quote that does not name both ends
  detail        TEXT NOT NULL,
  PRIMARY KEY (doc_id, kind)
);

CREATE TABLE card_line (                   -- what one report says about one company
  line_id       TEXT PRIMARY KEY,
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  field         TEXT NOT NULL,             -- product, customer, input, place, plant, rule, price, margin, risk
  item          TEXT NOT NULL,
  value         DOUBLE PRECISION,          -- a share as 0.62, a price in rupees
  high          DOUBLE PRECISION,          -- the upper end of a range
  unit          TEXT,
  edge_id       TEXT REFERENCES edge(edge_id),
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  page          INTEGER,
  quote         TEXT NOT NULL,
  known_from    TIMESTAMPTZ NOT NULL
);

CREATE TABLE card_driver (                 -- outside changes that would help or hurt
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  change        TEXT NOT NULL,             -- "a good monsoon"
  effect        SMALLINT NOT NULL CHECK (effect IN (-1, 1)),
  line_id       TEXT NOT NULL REFERENCES card_line(line_id),
  maker         TEXT NOT NULL,             -- the model: this is an idea, not a finding
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (company_id, change, line_id)
);

CREATE TABLE comovement (                  -- rule KG-3: from prices, never mixed with edges
  company_a     TEXT NOT NULL REFERENCES entity(entity_id),
  company_b     TEXT NOT NULL REFERENCES entity(entity_id),
  window_from   DATE NOT NULL,             -- the days it was estimated on
  window_to     DATE NOT NULL,
  days          INTEGER NOT NULL,
  correlation   DOUBLE PRECISION NOT NULL, -- of returns beyond the market
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (company_a, company_b, window_to)
);

CREATE TABLE edge_label (                  -- a person's judgement, for the 90% test
  edge_id       TEXT NOT NULL REFERENCES edge(edge_id),
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  labelled_at   TIMESTAMPTZ NOT NULL,
  supported     BOOLEAN NOT NULL,          -- does the quote show the link?
  note          TEXT NOT NULL,
  PRIMARY KEY (edge_id, doc_id, labelled_at)
);

-- Raw layer: never updated, never deleted
CREATE TABLE raw_document (
  doc_id        TEXT PRIMARY KEY,          -- sha256 of source_id + url + body
  source_id     TEXT NOT NULL,
  url           TEXT,
  lang          TEXT,
  title         TEXT,
  body          TEXT NOT NULL,
  published_at  TIMESTAMPTZ,               -- as claimed by the source
  available_at  TIMESTAMPTZ NOT NULL,      -- when WE could first have used it
  fetched_at    TIMESTAMPTZ NOT NULL,
  licence_tag   TEXT NOT NULL
);
CREATE TABLE clean_document (
  doc_id        TEXT PRIMARY KEY REFERENCES raw_document(doc_id),
  text_en       TEXT NOT NULL,
  story_id      TEXT NOT NULL,             -- near-duplicate cluster
  origin_id     TEXT NOT NULL,             -- first doc in the syndication chain
  source_tier   TEXT NOT NULL CHECK (source_tier IN
                ('official','measured','news','social')),
  quality_flags TEXT
);
CREATE TABLE entity (
  entity_id     TEXT PRIMARY KEY,
  kind          TEXT NOT NULL,             -- company, product, group, policy...
  canonical     TEXT NOT NULL
);
CREATE TABLE entity_alias (
  entity_id     TEXT NOT NULL REFERENCES entity(entity_id),
  alias         TEXT NOT NULL,
  lang          TEXT NOT NULL,
  known_from    TIMESTAMPTZ NOT NULL
);
CREATE TABLE security (
  security_id   TEXT PRIMARY KEY,          -- ISIN
  issuer_id     TEXT NOT NULL REFERENCES entity(entity_id),
  symbol        TEXT NOT NULL,
  exchange      TEXT NOT NULL,
  listed_from   DATE NOT NULL,
  listed_to     DATE,
  shortable     BOOLEAN NOT NULL
);
CREATE TABLE event (
  event_id      TEXT PRIMARY KEY,
  thread_id     TEXT NOT NULL,             -- links stages of one saga
  class         TEXT NOT NULL,
  stage         TEXT NOT NULL,
  available_at  TIMESTAMPTZ NOT NULL,
  prob_before   DOUBLE PRECISION NOT NULL,
  prob_after    DOUBLE PRECISION NOT NULL,
  record        JSON NOT NULL
);
CREATE TABLE edge (
  edge_id       TEXT PRIMARY KEY,
  src           TEXT NOT NULL REFERENCES entity(entity_id),
  rel           TEXT NOT NULL,
  dst           TEXT NOT NULL REFERENCES entity(entity_id),
  sign          SMALLINT NOT NULL CHECK (sign IN (-1, 0, 1)),
  origin        TEXT NOT NULL CHECK (origin IN ('extracted','imagined')),
  strength      DOUBLE PRECISION,          -- share, elasticity or rate
  strength_unit TEXT,
  valid_from    DATE NOT NULL,             -- true in the world from
  valid_to      DATE
);
CREATE TABLE edge_evidence (
  edge_id       TEXT NOT NULL REFERENCES edge(edge_id),
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  stance        TEXT NOT NULL CHECK (stance IN ('supports','contradicts')),
  tier          TEXT NOT NULL,
  origin_id     TEXT NOT NULL,             -- independence is counted on this
  quote         TEXT NOT NULL,             -- verbatim, checked by code
  known_from    TIMESTAMPTZ NOT NULL       -- copy of available_at
);
CREATE TABLE prediction (                  -- the ledger: insert only
  prediction_id TEXT PRIMARY KEY,
  decided_at    TIMESTAMPTZ NOT NULL,
  event_id      TEXT NOT NULL REFERENCES event(event_id),
  security_id   TEXT REFERENCES security(security_id),
  channel       TEXT NOT NULL CHECK (channel IN ('CHAIN','TEXT')),
  signal_class  TEXT NOT NULL,             -- includes REJECT
  reasons       TEXT NOT NULL,
  mean_bps      DOUBLE PRECISION NOT NULL,
  sd_bps        DOUBLE PRECISION NOT NULL,
  half_life_d   DOUBLE PRECISION NOT NULL,
  is_baseline   BOOLEAN NOT NULL,
  model_version TEXT NOT NULL,
  record        JSON NOT NULL,             -- full chain and all inputs
  prev_hash     TEXT NOT NULL,
  row_hash      TEXT NOT NULL              -- sha256(prev_hash + row)
);
CREATE TABLE hop_outcome (
  prediction_id TEXT NOT NULL REFERENCES prediction(prediction_id),
  hop_index     INTEGER NOT NULL,
  stated_prob   DOUBLE PRECISION NOT NULL,
  came_true     BOOLEAN,                   -- NULL until resolvable
  resolved_at   TIMESTAMPTZ,
  resolver      TEXT                       -- dataset or person
);
CREATE TABLE return_outcome (
  prediction_id TEXT NOT NULL REFERENCES prediction(prediction_id),
  horizon_d     INTEGER NOT NULL,
  car_bps       DOUBLE PRECISION NOT NULL,
  benchmark     TEXT NOT NULL,             -- synthetic control or factor model
  measured_at   TIMESTAMPTZ NOT NULL
);

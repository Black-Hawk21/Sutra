-- Phase 2: text intake, cleaning, NSE data, quality checks.

-- The paper's clean_document allows one version per document and has no place
-- for the version (CLN-1). Nothing has written to it yet, so it is replaced.
DROP TABLE clean_document;

CREATE TABLE raw_flag (                    -- what the intake noticed
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  flag          TEXT NOT NULL,
  PRIMARY KEY (doc_id, flag)
);

CREATE TABLE clean_setup (                 -- everything that decides the result
  clean_version TEXT PRIMARY KEY,          -- hash of the body
  body          TEXT NOT NULL
);
CREATE TABLE clean_document (
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  clean_version TEXT NOT NULL REFERENCES clean_setup(clean_version),
  text          TEXT NOT NULL,             -- tidy text, original language
  text_en       TEXT,                      -- NULL while it waits for a translator
  lang          TEXT NOT NULL,
  publisher     TEXT NOT NULL,             -- who says it: web domain or a name
  source_tier   TEXT NOT NULL CHECK (source_tier IN
                ('official','measured','news','social')),
  story_id      TEXT NOT NULL,             -- cluster of copies
  origin_id     TEXT NOT NULL,             -- independence is counted on this
  credit        TEXT,                      -- agency named in the text
  same_text     TEXT NOT NULL,             -- hash of the words, finds exact copies
  quality_flags TEXT NOT NULL,             -- JSON list
  PRIMARY KEY (doc_id, clean_version)
);
CREATE INDEX clean_same_text ON clean_document (clean_version, same_text);

CREATE TABLE shingle (                     -- a sample of five-word pieces
  clean_version TEXT NOT NULL,
  value         BIGINT NOT NULL,
  doc_id        TEXT NOT NULL
);
CREATE INDEX shingle_value ON shingle (clean_version, value);

CREATE TABLE passage (
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  clean_version TEXT NOT NULL,
  seq           INTEGER NOT NULL,
  text          TEXT NOT NULL,
  PRIMARY KEY (doc_id, clean_version, seq)
);

CREATE TABLE doc_mention (
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  clean_version TEXT NOT NULL,
  entity_id     TEXT NOT NULL REFERENCES entity(entity_id),
  alias         TEXT NOT NULL,
  mentions      INTEGER NOT NULL,
  known_from    TIMESTAMPTZ NOT NULL,      -- later of the document and the alias
  PRIMARY KEY (doc_id, clean_version, entity_id, alias)
);

-- A deleted post (TXT-8). The row in raw_document stays, its text is blanked.
CREATE TABLE raw_removal (
  doc_id        TEXT PRIMARY KEY,
  removed_at    TIMESTAMPTZ NOT NULL,
  reason        TEXT NOT NULL
);

-- What the intake refused, and why. Fix the cause and send the item again.
CREATE TABLE quarantine (
  item_id       TEXT PRIMARY KEY,          -- hash of feed + reason + item
  feed          TEXT NOT NULL,
  received_at   TIMESTAMPTZ NOT NULL,
  reason        TEXT NOT NULL,
  item          TEXT NOT NULL              -- the start of it
);

-- A name that no longer belongs to an entity, dated like edge_closure.
CREATE TABLE alias_closure (
  entity_id     TEXT NOT NULL REFERENCES entity(entity_id),
  alias         TEXT NOT NULL,
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (entity_id, alias, known_from)
);
-- Words of which one must be near before an unclear name counts ("Scorpio").
CREATE TABLE alias_context (
  entity_id     TEXT NOT NULL REFERENCES entity(entity_id),
  alias         TEXT NOT NULL,
  words         TEXT NOT NULL,             -- JSON list
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (entity_id, alias, known_from)
);

CREATE TABLE nse_file (
  sha256        TEXT PRIMARY KEY,
  name          TEXT NOT NULL,
  kind          TEXT NOT NULL CHECK (kind IN ('prices','actions','securities','index')),
  day           DATE,                      -- the date INSIDE the file
  rows_read     INTEGER NOT NULL,
  rows_new      INTEGER NOT NULL,
  rows_unknown  INTEGER NOT NULL,          -- security not in our list
  available_at  TIMESTAMPTZ NOT NULL
);
CREATE TABLE price_day (                   -- never adjusted, never overwritten
  security_id   TEXT NOT NULL REFERENCES security(security_id),
  day           DATE NOT NULL,
  series        TEXT NOT NULL,
  open          DOUBLE PRECISION NOT NULL,
  high          DOUBLE PRECISION NOT NULL,
  low           DOUBLE PRECISION NOT NULL,
  close         DOUBLE PRECISION NOT NULL,
  volume        BIGINT NOT NULL,
  value_inr     DOUBLE PRECISION NOT NULL,
  available_at  TIMESTAMPTZ NOT NULL,      -- a corrected price is a new row
  PRIMARY KEY (security_id, day, series, available_at)
);
CREATE TABLE corporate_action (
  security_id   TEXT NOT NULL REFERENCES security(security_id),
  ex_date       DATE NOT NULL,
  purpose       TEXT NOT NULL,             -- as printed by NSE
  kind          TEXT NOT NULL CHECK (kind IN ('split','bonus','dividend','other')),
  share_factor  DOUBLE PRECISION NOT NULL, -- 0.5 when one share becomes two
  cash_inr      DOUBLE PRECISION NOT NULL, -- per share
  available_at  TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (security_id, ex_date, purpose)
);
CREATE TABLE index_member (                -- one snapshot per file
  index_name    TEXT NOT NULL,
  day           DATE NOT NULL,
  security_id   TEXT NOT NULL REFERENCES security(security_id),
  available_at  TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (index_name, day, security_id)
);

CREATE TABLE quality_check (
  checked_at    TIMESTAMPTZ NOT NULL,
  as_of         TIMESTAMPTZ NOT NULL,
  name          TEXT NOT NULL,
  subject       TEXT NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('ok','alert','waiting')),
  detail        TEXT NOT NULL,
  PRIMARY KEY (checked_at, name, subject)
);

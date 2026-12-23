-- Phase 3: events. The table "event" is the paper's (schema.sql). Each row is one
-- step of one story. Rows are only added, never changed.

CREATE TABLE event_reading (               -- one row per text the engine has dealt with
  doc_id        TEXT PRIMARY KEY REFERENCES raw_document(doc_id),
  status        TEXT NOT NULL CHECK (status IN ('read','copy','not_relevant','failed')),
  read_at       TIMESTAMPTZ NOT NULL,
  reader        TEXT,                      -- model and prompt version
  events        INTEGER NOT NULL,          -- steps this text added
  facts         INTEGER NOT NULL,          -- facts with a quote that was found
  facts_dropped INTEGER NOT NULL,          -- facts whose quote was not (EVT-1)
  detail        TEXT NOT NULL
);

CREATE TABLE event_evidence (              -- every text that supports a step
  event_id      TEXT NOT NULL REFERENCES event(event_id),
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  quote         TEXT NOT NULL,             -- verbatim, found by code
  known_from    TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (event_id, doc_id)
);

CREATE TABLE event_entity (
  event_id      TEXT NOT NULL REFERENCES event(event_id),
  entity_id     TEXT NOT NULL REFERENCES entity(entity_id),
  known_from    TIMESTAMPTZ NOT NULL,      -- later of the text and the name
  PRIMARY KEY (event_id, entity_id)
);

CREATE TABLE event_review (                -- what a person should look at (EVT-3)
  review_id     TEXT PRIMARY KEY,
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  reason        TEXT NOT NULL,
  item          TEXT NOT NULL,
  found_at      TIMESTAMPTZ NOT NULL
);

CREATE TABLE text_warning (                -- words aimed at the AI, cut before it reads
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  words         TEXT NOT NULL,
  found_at      TIMESTAMPTZ NOT NULL
);

CREATE TABLE event_label (                 -- a person's judgement, for the 90% test
  event_id      TEXT NOT NULL REFERENCES event(event_id),
  labelled_at   TIMESTAMPTZ NOT NULL,
  stage_right   BOOLEAN NOT NULL,
  note          TEXT NOT NULL,
  PRIMARY KEY (event_id, labelled_at)
);

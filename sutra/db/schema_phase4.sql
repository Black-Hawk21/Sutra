-- Phase 4: claims, beliefs, source records.

-- The paper's claim table has no place for the measure, for who printed the claim, or
-- for WHEN it was found right or wrong, which rule TXT-9 needs. Its belief table cannot
-- hold two units of one aspect apart. Nothing has written to either yet, so both are
-- replaced, as phase 2 did with clean_document.
DROP TABLE belief;
DROP TABLE claim;

CREATE TABLE claim_reading (               -- one row per text the claim reader has dealt with
  doc_id        TEXT PRIMARY KEY REFERENCES raw_document(doc_id),
  status        TEXT NOT NULL CHECK (status IN ('read','copy','no_company','failed')),
  read_at       TIMESTAMPTZ NOT NULL,
  reader        TEXT,                      -- model and prompt version
  claims        INTEGER NOT NULL,
  dropped       INTEGER NOT NULL,          -- claims whose words are not in the text (TXT-2)
  detail        TEXT NOT NULL
);

CREATE TABLE claim (                       -- insert only
  claim_id      TEXT PRIMARY KEY,
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  origin_id     TEXT NOT NULL,             -- copies of one story share it
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  aspect        TEXT NOT NULL,
  topic         TEXT NOT NULL,             -- what one belief is about: "revenue, growth"
  unit          TEXT NOT NULL,             -- growth, points, percent, INR, USD, number, level
  value         DOUBLE PRECISION NOT NULL, -- in that unit. A level is -2..+2
  half_range    DOUBLE PRECISION NOT NULL, -- "12-14%" is 13 with a half range of 1
  lean          DOUBLE PRECISION NOT NULL, -- how good for the business, -2..+2
  period        TEXT,                      -- FY2027-Q1, or NULL when the text does not say
  modality      TEXT NOT NULL CHECK (modality IN
                ('fact','guidance','forecast','opinion','rumour','joke')),
  basis         TEXT NOT NULL CHECK (basis IN ('fundamental','technical','flow','none')),
  speaker       TEXT NOT NULL,             -- as written, or empty for the text itself
  speaker_key   TEXT NOT NULL,             -- who says it, not who prints it. People: a hash
  speaker_kind  TEXT NOT NULL,             -- a word from start_records
  outlet        TEXT NOT NULL,             -- who prints it
  tier          TEXT NOT NULL,             -- of the outlet
  marks         TEXT NOT NULL,             -- JSON list: interest, scanned, expected_before
  quote         TEXT NOT NULL,
  available_at  TIMESTAMPTZ NOT NULL,
  read_at       TIMESTAMPTZ NOT NULL
);
CREATE INDEX claim_topic ON claim (company_id, topic, period);

CREATE TABLE belief (                      -- insert only: a full history
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  topic         TEXT NOT NULL,
  period        TEXT NOT NULL,
  as_of         TIMESTAMPTZ NOT NULL,
  aspect        TEXT NOT NULL,
  mean          DOUBLE PRECISION NOT NULL,
  variance      DOUBLE PRECISION NOT NULL,
  origin        TEXT NOT NULL,             -- expected (set beforehand), opened, or claim
  revision      DOUBLE PRECISION,          -- change of the mean. NULL if nothing was expected
  surprise      DOUBLE PRECISION,          -- in standard deviations, equation 10
  cause_claim   TEXT REFERENCES claim(claim_id),
  detail        TEXT NOT NULL,
  stored_at     TIMESTAMPTZ NOT NULL,      -- when the row was really written (TXT-5)
  PRIMARY KEY (company_id, topic, period, as_of)
);

CREATE TABLE claim_effect (                -- what each claim did, and why
  claim_id      TEXT PRIMARY KEY REFERENCES claim(claim_id),
  effect        TEXT NOT NULL CHECK (effect IN ('moved','opened','held','attention','none')),
  reason        TEXT NOT NULL
);

CREATE TABLE claim_check (                 -- a claim that turned out right or wrong
  claim_id      TEXT PRIMARY KEY REFERENCES claim(claim_id),
  known_from    TIMESTAMPTZ NOT NULL,      -- when the true figure was known
  correct       BOOLEAN NOT NULL,
  truth         DOUBLE PRECISION NOT NULL
);

CREATE TABLE claim_label (                 -- a person's judgement, for the 90% test
  claim_id      TEXT NOT NULL REFERENCES claim(claim_id),
  labelled_at   TIMESTAMPTZ NOT NULL,
  wrong         TEXT NOT NULL,             -- JSON list of fields. Empty: all right
  note          TEXT NOT NULL,
  PRIMARY KEY (claim_id, labelled_at)
);

CREATE TABLE mask_audit (                  -- rule TXT-6
  doc_id        TEXT PRIMARY KEY REFERENCES raw_document(doc_id),
  read_at       TIMESTAMPTZ NOT NULL,
  reader        TEXT NOT NULL,
  claims_plain  INTEGER NOT NULL,
  claims_masked INTEGER NOT NULL,
  claims_same   INTEGER NOT NULL,
  lean_shift    DOUBLE PRECISION NOT NULL  -- mean lean with names minus without
);

CREATE TABLE text_score (                  -- single scores, for the ladder of baselines only
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  scorer        TEXT NOT NULL,             -- the model and its version
  score         DOUBLE PRECISION NOT NULL,
  scored_at     TIMESTAMPTZ NOT NULL,
  PRIMARY KEY (doc_id, company_id, scorer)
);

CREATE TABLE hash_salt (                   -- made once, never shown (TXT-8)
  salt          TEXT PRIMARY KEY
);

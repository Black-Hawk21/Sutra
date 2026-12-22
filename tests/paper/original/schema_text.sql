-- Tables for the text channel
CREATE TABLE source_profile (              -- one row per outlet or author
  source_key    TEXT NOT NULL,             -- authors: salted hash, never a name
  as_of         DATE NOT NULL,
  kind          TEXT NOT NULL CHECK (kind IN ('outlet','author','company')),
  claims_right  INTEGER NOT NULL,
  claims_total  INTEGER NOT NULL,
  mean_car_bps  DOUBLE PRECISION,          -- after this source's calls
  first_share   DOUBLE PRECISION,          -- how often it was the origin
  PRIMARY KEY (source_key, as_of)
);
CREATE TABLE claim (
  claim_id      TEXT PRIMARY KEY,
  doc_id        TEXT NOT NULL REFERENCES raw_document(doc_id),
  origin_id     TEXT NOT NULL,
  speaker_key   TEXT NOT NULL,             -- who says it, not who prints it
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  aspect        TEXT NOT NULL,
  value         DOUBLE PRECISION NOT NULL, -- number, or a rubric level -2..+2
  unit          TEXT NOT NULL,
  period        TEXT,                      -- e.g. FY2027-Q1
  modality      TEXT NOT NULL CHECK (modality IN
                ('fact','guidance','forecast','opinion','rumour','joke')),
  basis         TEXT NOT NULL CHECK (basis IN
                ('fundamental','technical','flow','none')),
  quote         TEXT NOT NULL,
  available_at  TIMESTAMPTZ NOT NULL,
  resolved      BOOLEAN,                   -- NULL until checkable
  correct       BOOLEAN
);
CREATE TABLE belief (                      -- insert only: a full history
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  aspect        TEXT NOT NULL,
  period        TEXT NOT NULL,
  as_of         TIMESTAMPTZ NOT NULL,
  mean          DOUBLE PRECISION NOT NULL,
  variance      DOUBLE PRECISION NOT NULL,
  cause_claim   TEXT REFERENCES claim(claim_id),
  PRIMARY KEY (company_id, aspect, period, as_of)
);
CREATE TABLE crowd_day (
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  day           DATE NOT NULL,
  platform      TEXT NOT NULL,
  posts         INTEGER NOT NULL,          -- from count endpoints if possible
  sampled       INTEGER NOT NULL,
  voices        DOUBLE PRECISION NOT NULL,
  attention_z   DOUBLE PRECISION NOT NULL,
  stance_fund   DOUBLE PRECISION,          -- fundamental reasons only
  stance_tech   DOUBLE PRECISION,          -- technical reasons only
  disagreement  DOUBLE PRECISION,
  branching     DOUBLE PRECISION,
  coordination  DOUBLE PRECISION NOT NULL,
  PRIMARY KEY (company_id, day, platform)
);
CREATE TABLE narrative (
  narrative_id  TEXT NOT NULL,
  as_of         DATE NOT NULL,
  label         TEXT NOT NULL,
  phase         TEXT NOT NULL CHECK (phase IN
                ('birth','growth','peak','decline','dormant')),
  voices        DOUBLE PRECISION NOT NULL,
  branching     DOUBLE PRECISION,
  PRIMARY KEY (narrative_id, as_of)
);
CREATE TABLE narrative_exposure (
  narrative_id  TEXT NOT NULL,
  company_id    TEXT NOT NULL REFERENCES entity(entity_id),
  as_of         DATE NOT NULL,
  exposure      DOUBLE PRECISION NOT NULL,
  PRIMARY KEY (narrative_id, company_id, as_of)
);

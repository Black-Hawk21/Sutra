-- PostgreSQL only. raw_document may be added to. The one change allowed is
-- blanking the text of a post that was deleted at its source (TXT-8).
CREATE FUNCTION raw_only_blank() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'UPDATE' AND NEW.body = '' AND NEW.title IS NULL
     AND (NEW.doc_id, NEW.source_id, NEW.available_at, NEW.fetched_at, NEW.licence_tag)
       = (OLD.doc_id, OLD.source_id, OLD.available_at, OLD.fetched_at, OLD.licence_tag)
     AND NEW.published_at IS NOT DISTINCT FROM OLD.published_at THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'raw_document is append-only: % refused', TG_OP;
END $$;
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE ON raw_document
  FOR EACH ROW EXECUTE FUNCTION raw_only_blank();
CREATE TRIGGER insert_only BEFORE UPDATE OR DELETE OR TRUNCATE ON price_day
  FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

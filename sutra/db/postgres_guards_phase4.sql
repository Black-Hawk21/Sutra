-- PostgreSQL only. The new belief table needs the paper's guard again.
DROP TRIGGER IF EXISTS insert_only ON belief;
CREATE TRIGGER insert_only BEFORE UPDATE OR DELETE OR TRUNCATE ON belief
  FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();

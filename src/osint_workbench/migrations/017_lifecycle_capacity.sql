-- Policy admission belongs in the transaction that changes the policy. In
-- particular, the collector cannot read the history and can race other inserts.
-- Only the migration owner may inspect or change the derived counter directly.
LOCK TABLE ow.lifecycle_control, ow.lifecycle_items, ow.lifecycle_holds,
  ow.lifecycle_tombstones, ow.lifecycle_events IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
  IF current_setting('server_encoding') <> 'UTF8' OR EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c WHERE c.oid IN (
      'ow.lifecycle_control'::regclass, 'ow.lifecycle_items'::regclass,
      'ow.lifecycle_holds'::regclass, 'ow.lifecycle_tombstones'::regclass,
      'ow.lifecycle_events'::regclass
    ) AND (c.relowner <> (SELECT oid FROM pg_catalog.pg_roles WHERE rolname=current_user)
           OR c.relrowsecurity)
  ) THEN
    RAISE EXCEPTION USING ERRCODE = 'OW004',
      MESSAGE = 'lifecycle capacity requires the policy owner and UTF8 without row security';
  END IF;
END $$;

ALTER TABLE ow.lifecycle_control ADD CONSTRAINT lifecycle_revision_limit
  CHECK (revision <= 100000);

-- Recovery may receive all table privileges in ow. Keep derived state
-- outside that schema and outside both checkpoint layouts.
CREATE SCHEMA ow_capacity;
REVOKE ALL ON SCHEMA ow_capacity FROM PUBLIC;
CREATE TABLE ow_capacity.policy (
  singleton boolean PRIMARY KEY CHECK (singleton),
  policy_rows bigint NOT NULL CHECK (policy_rows >= 0),
  policy_bytes bigint NOT NULL CHECK (policy_bytes > 0),
  nonempty name[] NOT NULL,
  CONSTRAINT lifecycle_export_limit CHECK (policy_rows <= 100000 AND policy_bytes <= 33554432)
);
REVOKE ALL ON ow_capacity.policy FROM PUBLIC;

-- The policy uses string keys, strings, booleans, integers and nulls. jsonb
-- includes the spaces after colons and commas. Key order cannot change length.
-- Count ASCII escapes for DEL, BMP characters and supplementary pairs exactly.
CREATE FUNCTION ow_capacity.json_bytes(value text) RETURNS bigint
LANGUAGE sql IMMUTABLE STRICT SET search_path = pg_catalog, pg_temp AS $$
  SELECT length(value)::bigint + CASE
    WHEN octet_length(value) = length(value) AND strpos(value, chr(127)) = 0 THEN 0
    ELSE 5 * regexp_count(value COLLATE "C", '[^ -~]')
       + 6 * regexp_count(value COLLATE "C", '[\U00010000-\U0010ffff]')
  END
$$;
REVOKE ALL ON FUNCTION ow_capacity.json_bytes(text) FROM PUBLIC;

-- Seed an upgrade from actual data. One excess row per table suffices to
-- reject oversized history. This owner-only measurement also checks the
-- incremental counter without trusting it.
CREATE FUNCTION ow_capacity.measure() RETURNS ow_capacity.policy
LANGUAGE sql STABLE SET search_path = pg_catalog, pg_temp SET timezone = 'UTC' AS $$
  WITH sections(section, n, bytes) AS (
    SELECT 'lifecycle_items'::name, count(*), sum(ow_capacity.json_bytes(to_jsonb(t)::text))
      FROM (SELECT * FROM ow.lifecycle_items LIMIT 100001) t
    UNION ALL
    SELECT 'lifecycle_holds', count(*), sum(ow_capacity.json_bytes(to_jsonb(t)::text))
      FROM (SELECT * FROM ow.lifecycle_holds LIMIT 100001) t
    UNION ALL
    SELECT 'lifecycle_tombstones', count(*), sum(ow_capacity.json_bytes(to_jsonb(t)::text))
      FROM (SELECT * FROM ow.lifecycle_tombstones LIMIT 100001) t
    UNION ALL
    SELECT 'lifecycle_events', count(*), sum(ow_capacity.json_bytes(to_jsonb(t)::text))
      FROM (SELECT * FROM ow.lifecycle_events LIMIT 100001) t
  ), envelope AS (
    SELECT octet_length(jsonb_build_object(
      'sha256', repeat('0',64), 'payload', jsonb_build_object(
        'format',1, 'kind','lifecycle_policy', 'control',to_jsonb(c),
        'tables',jsonb_build_object(
          'lifecycle_items','[]'::jsonb, 'lifecycle_holds','[]'::jsonb,
          'lifecycle_tombstones','[]'::jsonb, 'lifecycle_events','[]'::jsonb
        )
      )
    )::text) AS bytes FROM ow.lifecycle_control c
  )
  SELECT true, sum(n)::bigint,
         (sum(coalesce(bytes,0) + 2 * greatest(n - 1, 0)) + (SELECT bytes FROM envelope))::bigint,
         ARRAY(SELECT section FROM sections WHERE n > 0 ORDER BY section)
    FROM sections
$$;
REVOKE ALL ON FUNCTION ow_capacity.measure() FROM PUBLIC;
INSERT INTO ow_capacity.policy SELECT * FROM ow_capacity.measure();

-- No application role can delete or truncate policy rows. A transition table
-- contains only successful inserts, including for ON CONFLICT DO NOTHING.
-- UPDATE of the singleton serializes deltas and rechecks the constraint on
-- the latest row. Rollback releases the entire reservation with its effects.
CREATE FUNCTION ow.guard_lifecycle_capacity() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp
SET timezone = 'UTC' AS $$
DECLARE
  added bigint := 0;
  delta bigint;
BEGIN
  IF TG_TABLE_SCHEMA <> 'ow' OR TG_TABLE_NAME NOT IN
     ('lifecycle_items','lifecycle_holds','lifecycle_tombstones','lifecycle_events','lifecycle_control')
  THEN
    RAISE EXCEPTION 'unexpected lifecycle capacity target';
  END IF;
  IF TG_OP = 'INSERT' THEN
    SELECT count(*), sum(ow_capacity.json_bytes(to_jsonb(t)::text))
      INTO added, delta FROM inserted_policy_rows t;
    IF added = 0 THEN RETURN NULL; END IF;
  ELSIF TG_OP = 'UPDATE' THEN
    delta := ow_capacity.json_bytes(to_jsonb(NEW)::text)
           - ow_capacity.json_bytes(to_jsonb(OLD)::text);
  ELSE
    RAISE EXCEPTION 'unexpected lifecycle capacity operation';
  END IF;
  UPDATE ow_capacity.policy SET
    policy_rows = policy_rows + added,
    policy_bytes = policy_bytes + delta + 2 * added
      - CASE WHEN added > 0 AND NOT TG_TABLE_NAME = ANY(nonempty) THEN 2 ELSE 0 END,
    nonempty = CASE WHEN added > 0 AND NOT TG_TABLE_NAME = ANY(nonempty)
                    THEN array_append(nonempty, TG_TABLE_NAME) ELSE nonempty END
  WHERE singleton;
  IF NOT FOUND THEN
    RAISE EXCEPTION USING ERRCODE = 'OW004', MESSAGE = 'missing lifecycle capacity';
  END IF;
  RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION ow.guard_lifecycle_capacity() FROM PUBLIC;

-- Site-specific default privileges may contain explicit grants besides
-- PUBLIC. Do not silently adopt a writable counter or callable definer.
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM pg_catalog.pg_namespace n, aclexplode(n.nspacl) a
      WHERE n.nspname='ow_capacity' AND a.grantee<>n.nspowner
    UNION ALL
    SELECT 1 FROM pg_catalog.pg_class c, aclexplode(c.relacl) a
      WHERE c.oid='ow_capacity.policy'::regclass AND a.grantee<>c.relowner
    UNION ALL
    SELECT 1 FROM pg_catalog.pg_proc p, aclexplode(p.proacl) a
      WHERE p.oid IN ('ow.guard_lifecycle_capacity()'::regprocedure,
                      'ow_capacity.measure()'::regprocedure,
                      'ow_capacity.json_bytes(text)'::regprocedure)
        AND a.grantee<>p.proowner
  ) THEN
    RAISE EXCEPTION USING ERRCODE = 'OW004',
      MESSAGE = 'lifecycle capacity requires private default privileges';
  END IF;
END $$;

CREATE TRIGGER reserve_policy_rows AFTER INSERT ON ow.lifecycle_items
  REFERENCING NEW TABLE AS inserted_policy_rows FOR EACH STATEMENT
  EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER reserve_policy_rows AFTER INSERT ON ow.lifecycle_holds
  REFERENCING NEW TABLE AS inserted_policy_rows FOR EACH STATEMENT
  EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER reserve_policy_rows AFTER INSERT ON ow.lifecycle_tombstones
  REFERENCING NEW TABLE AS inserted_policy_rows FOR EACH STATEMENT
  EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER reserve_policy_rows AFTER INSERT ON ow.lifecycle_events
  REFERENCING NEW TABLE AS inserted_policy_rows FOR EACH STATEMENT
  EXECUTE FUNCTION ow.guard_lifecycle_capacity();

CREATE TRIGGER resize_policy_row AFTER UPDATE ON ow.lifecycle_control
  FOR EACH ROW EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER resize_policy_row AFTER UPDATE ON ow.lifecycle_items
  FOR EACH ROW EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER resize_policy_row AFTER UPDATE ON ow.lifecycle_holds
  FOR EACH ROW EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER resize_policy_row AFTER UPDATE ON ow.lifecycle_tombstones
  FOR EACH ROW EXECUTE FUNCTION ow.guard_lifecycle_capacity();
CREATE TRIGGER resize_policy_row AFTER UPDATE ON ow.lifecycle_events
  FOR EACH ROW EXECUTE FUNCTION ow.guard_lifecycle_capacity();

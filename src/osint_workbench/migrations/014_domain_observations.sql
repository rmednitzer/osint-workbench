-- A retained document may be observed repeatedly. Only a separate, append-only
-- reviewer decision can make an occurrence authoritative for its logical key.
CREATE TABLE ow.domain_observations (
    operation_id uuid PRIMARY KEY,
    source_id text NOT NULL,
    external_key text NOT NULL CHECK (external_key ~ '^[0-9a-f]{64}$'),
    generation bigint NOT NULL CHECK (generation > 0),
    previous_operation uuid REFERENCES ow.domain_observations DEFERRABLE INITIALLY DEFERRED,
    previous_accepted uuid,
    document_id text NOT NULL REFERENCES ow.documents,
    state_sha256 text NOT NULL CHECK (state_sha256 ~ '^[0-9a-f]{64}$'),
    canary_sha256 text NOT NULL CHECK (canary_sha256 ~ '^[0-9a-f]{64}$'),
    outcome text NOT NULL CHECK (outcome IN
      ('eligible','incomplete','canary_failed','removal_mismatch')),
    removed_count integer NOT NULL CHECK (removed_count BETWEEN 0 AND 1024),
    receipt_sha256 text NOT NULL CHECK (receipt_sha256 ~ '^[0-9a-f]{64}$'),
    observed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK ((generation=1)=(previous_operation IS NULL)),
    UNIQUE (source_id,external_key,generation),
    UNIQUE (operation_id,receipt_sha256)
);
CREATE TABLE ow.domain_acceptances (
    operation_id uuid PRIMARY KEY,
    receipt_sha256 text NOT NULL,
    confirm_removals boolean NOT NULL,
    database_principal text NOT NULL CHECK (length(database_principal) BETWEEN 1 AND 63),
    accepted_at timestamptz NOT NULL,
    FOREIGN KEY (operation_id,receipt_sha256)
        REFERENCES ow.domain_observations(operation_id,receipt_sha256)
);
ALTER TABLE ow.domain_observations ADD FOREIGN KEY (previous_accepted)
    REFERENCES ow.domain_acceptances DEFERRABLE INITIALLY DEFERRED;

-- Do not infer acceptance from the raw document head, a timestamp or a hash.
CREATE VIEW ow.domain_history WITH (security_barrier=true) AS
 SELECT o.*,s.raw_sha256,a.accepted_at
 FROM ow.domain_observations o
 JOIN ow.visible_documents d USING (document_id,source_id,external_key)
 JOIN ow.snapshots s ON s.snapshot_id=d.snapshot_id AND s.source_id=o.source_id
 LEFT JOIN ow.domain_acceptances a USING (operation_id)
 WHERE s.extractor='domain-snapshot/1' AND s.raw_sha256=s.text_sha256;
CREATE VIEW ow.domain_current WITH (security_barrier=true) AS
 SELECT DISTINCT ON (source_id,external_key) * FROM ow.domain_history
 WHERE accepted_at IS NOT NULL ORDER BY source_id,external_key,generation DESC;

-- Runtime inserts must extend the same stream even outside the CLI. Owners
-- restore verified checkpoints in storage order, with deferred references.
CREATE FUNCTION ow.guard_domain_observation() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE
    latest record;
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper)
       OR current_user=(SELECT pg_get_userbyid(relowner) FROM pg_class
                        WHERE oid='ow.domain_observations'::regclass) THEN
        RETURN NEW;
    END IF;
    IF NOT pg_has_role(current_user,'ow_writer','USAGE')
       OR pg_has_role(session_user,'ow_reviewer','MEMBER') THEN
        RAISE EXCEPTION 'separate writer credential required'
            USING ERRCODE='insufficient_privilege';
    END IF;
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION 'read committed required' USING ERRCODE='check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.source_id || ':' || NEW.external_key, 14));
    SELECT operation_id,generation INTO latest FROM ow.domain_history
        WHERE source_id=NEW.source_id AND external_key=NEW.external_key
        ORDER BY generation DESC LIMIT 1;
    IF NEW.generation<>coalesce(latest.generation,0)+1
       OR NEW.previous_operation IS DISTINCT FROM latest.operation_id
       OR NEW.previous_accepted IS DISTINCT FROM
         (SELECT operation_id FROM ow.domain_current
          WHERE source_id=NEW.source_id AND external_key=NEW.external_key)
       OR NOT EXISTS (SELECT 1 FROM ow.visible_documents d
          JOIN ow.visible_snapshots s USING (snapshot_id,source_id)
          WHERE d.source_id=NEW.source_id AND d.external_key=NEW.external_key
            AND d.document_id=NEW.document_id AND s.extractor='domain-snapshot/1'
            AND s.raw_sha256=s.text_sha256) THEN
        RAISE EXCEPTION 'invalid domain observation' USING ERRCODE='check_violation';
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ow.guard_domain_observation() FROM PUBLIC;
CREATE TRIGGER guard_domain_observation BEFORE INSERT ON ow.domain_observations
    FOR EACH ROW EXECUTE FUNCTION ow.guard_domain_observation();

CREATE FUNCTION ow.guard_domain_acceptance() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE
    candidate ow.domain_history%ROWTYPE;
BEGIN
    -- Restore preserves the original principal and timestamp under owner custody.
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname=current_user AND rolsuper)
       OR current_user=(SELECT pg_get_userbyid(relowner) FROM pg_class
                        WHERE oid='ow.domain_acceptances'::regclass) THEN
        RETURN NEW;
    END IF;
    IF session_user<>current_user OR NOT pg_has_role(current_user,'ow_reviewer','USAGE')
       OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname NOT IN (session_user,'ow_reviewer')
         AND pg_has_role(session_user,oid,'MEMBER')) THEN
        RAISE EXCEPTION 'separate reviewer credential required'
            USING ERRCODE='insufficient_privilege';
    END IF;
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION 'read committed required' USING ERRCODE='check_violation';
    END IF;
    SELECT * INTO STRICT candidate FROM ow.domain_history WHERE operation_id=NEW.operation_id;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        candidate.source_id || ':' || candidate.external_key, 14));
    -- Take a fresh snapshot after waiting. Refuse even a direct stale insert.
    SELECT * INTO STRICT candidate FROM ow.domain_history WHERE operation_id=NEW.operation_id;
    IF candidate.outcome<>'eligible' OR candidate.receipt_sha256<>NEW.receipt_sha256
       OR (candidate.removed_count>0)<>NEW.confirm_removals
       OR EXISTS (SELECT 1 FROM ow.domain_history
         WHERE source_id=candidate.source_id AND external_key=candidate.external_key
           AND generation>candidate.generation)
       OR candidate.previous_accepted IS DISTINCT FROM
         (SELECT operation_id FROM ow.domain_current
          WHERE source_id=candidate.source_id AND external_key=candidate.external_key) THEN
        RAISE EXCEPTION 'invalid domain acceptance' USING ERRCODE='check_violation';
    END IF;
    NEW.database_principal := session_user;
    NEW.accepted_at := clock_timestamp();
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ow.guard_domain_acceptance() FROM PUBLIC;
CREATE TRIGGER guard_domain_acceptance BEFORE INSERT ON ow.domain_acceptances
    FOR EACH ROW EXECUTE FUNCTION ow.guard_domain_acceptance();

GRANT INSERT (operation_id,source_id,external_key,generation,previous_operation,
    previous_accepted,document_id,state_sha256,canary_sha256,outcome,removed_count,
    receipt_sha256) ON ow.domain_observations TO ow_writer;
GRANT INSERT (operation_id,receipt_sha256,confirm_removals) ON ow.domain_acceptances
    TO ow_reviewer;
GRANT SELECT ON ow.domain_history,ow.domain_current TO ow_writer,ow_reviewer;
GRANT SELECT,DELETE ON ow.domain_observations,ow.domain_acceptances TO ow_purger;

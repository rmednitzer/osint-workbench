-- Publish only the recorded installed version, not migration hashes or rows.
-- Preserve the existing history owner; never repair ownership or default ACLs.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c
    JOIN pg_catalog.pg_roles r ON r.oid=c.relowner
    WHERE c.oid='ow.retrieval_migrations'::regclass AND r.rolname=current_user
  ) THEN
    RAISE EXCEPTION USING ERRCODE='OWR01', MESSAGE='retrieval history owner required';
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname='ow_reader') THEN
    RAISE EXCEPTION USING ERRCODE='OWR03', MESSAGE='retrieval reader role required';
  END IF;
END $$;

CREATE VIEW ow.retrieval_profile_status WITH (security_barrier=true) AS
SELECT CASE WHEN pg_catalog.count(*) > 0 AND pg_catalog.min(version)=1
                 AND pg_catalog.count(*)=pg_catalog.max(version)
            THEN pg_catalog.max(version) ELSE NULL END::integer AS version
FROM ow.retrieval_migrations;

-- A default ACL must not create even a temporary unreviewed application grant.
-- The transaction rolls back; no global or object default is repaired here.
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_class h
      ON h.oid='ow.retrieval_migrations'::regclass
    WHERE c.oid='ow.retrieval_profile_status'::regclass
      AND c.relkind='v' AND c.relowner=h.relowner
  ) OR EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c
    CROSS JOIN LATERAL pg_catalog.aclexplode(
      coalesce(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
    WHERE c.oid='ow.retrieval_profile_status'::regclass AND a.grantee<>c.relowner
  ) OR EXISTS (
    SELECT 1 FROM pg_catalog.pg_attribute c
    CROSS JOIN LATERAL pg_catalog.aclexplode(c.attacl) a
    WHERE c.attrelid='ow.retrieval_profile_status'::regclass
  ) THEN
    RAISE EXCEPTION USING ERRCODE='OWR02', MESSAGE='unexpected retrieval default ACL';
  END IF;
END $$;

REVOKE ALL ON ow.retrieval_profile_status FROM PUBLIC;
GRANT SELECT(version) ON ow.retrieval_profile_status TO ow_reader;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c JOIN pg_catalog.pg_class h
      ON h.oid='ow.retrieval_migrations'::regclass
    WHERE c.oid='ow.retrieval_profile_status'::regclass
      AND c.relkind='v' AND c.relowner=h.relowner
  ) OR EXISTS (
    SELECT 1 FROM pg_catalog.pg_class c
    CROSS JOIN LATERAL pg_catalog.aclexplode(
      coalesce(c.relacl,pg_catalog.acldefault('r',c.relowner))) a
    WHERE c.oid='ow.retrieval_profile_status'::regclass AND a.grantee<>c.relowner
  ) OR EXISTS (
    SELECT 1 FROM pg_catalog.pg_attribute c
    CROSS JOIN LATERAL pg_catalog.aclexplode(c.attacl) a
    WHERE c.attrelid='ow.retrieval_profile_status'::regclass
      AND (c.attname<>'version' OR a.grantee<>(SELECT oid FROM pg_catalog.pg_roles
        WHERE rolname='ow_reader') OR a.privilege_type<>'SELECT' OR a.is_grantable)
  ) OR 1 <> (
    SELECT count(*) FROM pg_catalog.pg_attribute c
    CROSS JOIN LATERAL pg_catalog.aclexplode(c.attacl) a
    WHERE c.attrelid='ow.retrieval_profile_status'::regclass AND c.attname='version'
      AND a.grantee=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname='ow_reader')
      AND a.privilege_type='SELECT' AND NOT a.is_grantable
  ) THEN
    RAISE EXCEPTION USING ERRCODE='OWR03', MESSAGE='unexpected retrieval status ACL';
  END IF;
END $$;

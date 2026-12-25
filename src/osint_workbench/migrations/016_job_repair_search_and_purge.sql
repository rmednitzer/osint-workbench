-- Operator repair of failed jobs, a terminal disposition for chunk events (ADR-0074), exact
-- search for CVE and GHSA identifiers (ADR-0072), and purge and run history (ADR-0077).

ALTER TABLE ow.job_events DROP CONSTRAINT job_events_event_check;
ALTER TABLE ow.job_events ADD CONSTRAINT job_events_event_check CHECK
  (event IN ('claimed','expired','succeeded','retry','failed','cancelled','requeued'));

-- An acknowledgement names the newest event of its job. A later event, such as a
-- requeue or a new failure, ends it. No login but the owner can change or remove one,
-- apart from the purge of its job.
CREATE TABLE ow.job_acknowledgements (
  job_id uuid NOT NULL REFERENCES ow.jobs,
  event_id bigint NOT NULL CHECK (event_id >= 0),
  actor text NOT NULL CHECK (length(actor) BETWEEN 1 AND 96),
  rationale text NOT NULL CHECK (length(rationale) BETWEEN 1 AND 2000),
  database_principal name NOT NULL DEFAULT session_user,
  acknowledged_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  PRIMARY KEY (job_id,event_id)
);
GRANT SELECT ON ow.job_acknowledgements TO ow_writer;
GRANT INSERT(job_id,event_id,actor,rationale) ON ow.job_acknowledgements TO ow_writer;
GRANT SELECT,DELETE ON ow.job_acknowledgements TO ow_purger;

-- A document.chunked row records that chunks were committed. No worker processes it,
-- so it is stored as done. The same applies to such a row in an older checkpoint. The
-- trigger runs after guard_worker_job, which admits only a ready row from a worker.
CREATE FUNCTION ow.record_chunk_event() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
  IF NEW.kind='document.chunked' AND (NEW.status IN ('ready','running')
       OR (NEW.status='failed' AND NEW.last_error='RECOVERY_RECONCILIATION_REQUIRED')) THEN
    NEW.status := 'succeeded';
    NEW.fence := NULL;
    NEW.lease_until := NULL;
    NEW.last_error := NULL;
  END IF;
  RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION ow.record_chunk_event() FROM PUBLIC;
CREATE TRIGGER record_chunk_event BEFORE INSERT ON ow.jobs
  FOR EACH ROW EXECUTE FUNCTION ow.record_chunk_event();

-- Only a row that has a history gets the event, so that the history does not end with a
-- failure. One event for every stored row would fill the row limit of checkpoints.
WITH recorded AS (
  UPDATE ow.jobs SET status='succeeded',fence=NULL,lease_until=NULL,last_error=NULL,
    updated_at=clock_timestamp()
  WHERE kind='document.chunked' AND (status IN ('ready','running')
    OR (status='failed' AND last_error='RECOVERY_RECONCILIATION_REQUIRED'))
  RETURNING job_id,attempt
)
INSERT INTO ow.job_events(job_id,attempt,event,code)
  SELECT job_id,attempt,'succeeded','EVENT_RECORDED' FROM recorded r
  WHERE EXISTS(SELECT 1 FROM ow.job_events e WHERE e.job_id=r.job_id);

CREATE OR REPLACE VIEW ow.pipeline_status AS
 SELECT (SELECT count(*) FROM ow.documents) AS documents,
        (SELECT count(*) FROM ow.snapshots) AS snapshots,
        (SELECT count(*) FROM ow.sources) AS sources,
        (SELECT count(*) FROM ow.jobs WHERE status='ready') AS ready_jobs,
        (SELECT count(*) FROM ow.jobs WHERE status='running') AS running_jobs,
        (SELECT count(*) FROM ow.jobs WHERE status='failed') AS failed_jobs,
        (SELECT count(*) FROM ow.jobs WHERE status='cancelled') AS cancelled_jobs,
        (SELECT count(*) FROM ow.chunks) AS chunks,
        (SELECT count(*) FROM ow.documents WHERE search_vector @@ '''partial index'''::tsquery)
          AS partially_indexed_documents,
        (SELECT count(*) FROM ow.jobs j WHERE j.status='failed' AND EXISTS(
           SELECT 1 FROM ow.job_acknowledgements a WHERE a.job_id=j.job_id
             AND a.event_id=coalesce((SELECT max(e.event_id) FROM ow.job_events e
                                      WHERE e.job_id=j.job_id),0)))
          AS acknowledged_failed_jobs;

-- Find CVE and GHSA identifiers wherever they stand (ADR-0072). A phrase search needs
-- word positions, and PostgreSQL stores none above 16,383 and at most 255 for one word.
-- Each identifier therefore becomes one lexeme without a position, such as
-- 'cve 2099-0002'. The parser splits words at a space, so no document can produce it.

-- The identifiers of a text, each once, in the order of their first occurrence. A letter
-- or digit directly before or behind makes a longer word, not an identifier. Typographic
-- hyphens count as hyphens.
CREATE FUNCTION ow.identifiers(value text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
    SELECT coalesce(array_agg(key ORDER BY first),'{}')
    FROM (
        SELECT regexp_replace(lower(found[1] COLLATE "C"),'-',' ') AS key, min(n) AS first
        FROM regexp_matches(
            translate(value,E'\u2010\u2011\u2012\u2013\u2212','-----'),
            '(?<![0-9A-Za-z])(?:[Cc][Vv][Ee]-[0-9]{4}-[0-9]{4,19}'
            '|[Gg][Hh][Ss][Aa](?:-[0-9A-Za-z]{4}){3})(?![0-9A-Za-z])',
            'g') WITH ORDINALITY AS match(found,n)
        GROUP BY 1
    ) keys
$$;

-- As in version 15, with the identifiers of the whole title and text added first, so
-- that they are in the index even if the words are not. 30,000 of them fit at their
-- longest. A text with more carries the mark of a partial index.
CREATE OR REPLACE FUNCTION ow.document_search_vector(title text, body text) RETURNS tsvector
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE
    -- The text is not markup. Without this space the parser skips every tag and all text
    -- after <script>, and it reads to the end of the text at every unclosed <!--.
    rest text := replace(coalesce(title,'') || ' ' || body, '<', '< ');
    identifiers text[] := ow.identifiers(coalesce(title,'') || ' ' || body);
    -- The mark is there from the start, so that it fits into a full index.
    vector tsvector := '''partial index''';
    partial boolean;
    lead text := '';
    piece text;
    whole text;
BEGIN
    -- The parser tries to read a host name or a path from each part of a run such as
    -- 4D-5A-90, a common form of hex dump, and reads to the end of the run each time.
    -- Estimate these steps. If they are too many, divide the long runs at punctuation.
    SELECT coalesce(sum(length(run[1])::bigint
                        * (length(run[1])-length(translate(run[1], '_.@~/-', '')))), 0)
           > 10000000
        INTO partial
        FROM regexp_matches(rest, '[0-9A-Za-z_.@-]{50,}|[~/.]{50,}', 'g') run;
    IF partial THEN
        rest := regexp_replace(rest, '[0-9A-Za-z_.@-]{49}[_.@-]|[~/.]{50}', E'\\& ', 'g');
    END IF;
    IF cardinality(identifiers) > 30000 THEN partial := true; END IF;
    vector := vector || array_to_tsvector(identifiers[1:30000]);
    WHILE rest <> '' LOOP
        piece := left(rest, 10000);
        IF length(rest) > 10000 THEN
            -- End the piece at a character that is white space for the parser in every
            -- locale. Without any, the cut can divide a word.
            whole := substring(piece from E'.*[ \t\n\r\f\x0B]');
            IF whole IS NULL THEN partial := true; ELSE piece := whole; END IF;
        END IF;
        rest := substring(rest from length(piece)+1);
        BEGIN
            -- Behind white space the parser reads ./a and ~/a as /a, but not at the start
            -- of its input. The leading space makes a later piece read as in the text.
            vector := vector || to_tsvector('simple', lead || piece);
        EXCEPTION WHEN program_limit_exceeded THEN
            partial := true;
            EXIT;
        END;
        lead := ' ';
    END LOOP;
    IF partial THEN RETURN vector; END IF;
    RETURN ts_delete(vector, 'partial index');
END $$;

-- The query of a search. websearch_to_tsquery reads an identifier as a phrase, which
-- needs positions. A term between white space that is exactly one identifier, apart from
-- punctuation around it, asks for its lexeme instead. Inside quotation marks that holds
-- only for an identifier that is quoted alone. A query without such a term is unchanged.
CREATE FUNCTION ow.search_query(query text) RETURNS tsquery
LANGUAGE plpgsql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
DECLARE
    -- Other white space, such as a no-break space, bounds a term like a space.
    segments text[] := string_to_array(translate(query,
        E'\f\x0B\u00A0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009'
        '\u200A\u2028\u2029\u202F\u205F\u3000', repeat(' ',20)),'"');
    -- Stands for an identifier while the query is parsed. No word of the query holds it.
    stem text := 'owidentifier';
    keys text[] := '{}';
    rebuilt text := '';
    segment text;
    term text;
    part text[];
    parsed text;
BEGIN
    WHILE strpos(lower(query),stem) > 0 LOOP stem := stem || 'x'; END LOOP;
    FOR i IN 1..cardinality(segments) LOOP
        -- Every second segment stands behind an opening quotation mark.
        segment := segments[i];
        IF i > 1 THEN rebuilt := rebuilt || '"'; END IF;
        FOR term IN SELECT hit[1] FROM regexp_matches(segment,
            CASE WHEN i % 2 = 0 THEN '^.*$' ELSE E'[^ \t\n\r]+|[ \t\n\r]+' END,
            'g') AS match(hit) LOOP
            part := regexp_match(
                translate(term,E'\u2010\u2011\u2012\u2013\u2212','-----'),
                E'^([- \t\n\r.,:;!?(){}<>\\[\\]\']*)'
                '([Cc][Vv][Ee]-[0-9]{4}-[0-9]{4,19}'
                '|[Gg][Hh][Ss][Aa](?:-[0-9A-Za-z]{4}){3})'
                '([- \t\n\r.,:;!?(){}<>\\[\\]\']*)$');
            IF part IS NULL THEN
                rebuilt := rebuilt || term;
            ELSE
                keys := keys || (ow.identifiers(part[2]))[1];
                -- Around the identifier keep the characters of the query. A typographic
                -- hyphen that became '-' there would exclude the identifier.
                rebuilt := rebuilt || left(term,length(part[1])) || stem || cardinality(keys)
                           || right(term,length(part[3]));
            END IF;
        END LOOP;
    END LOOP;
    IF cardinality(keys) = 0 THEN RETURN websearch_to_tsquery('simple', query); END IF;
    parsed := websearch_to_tsquery('simple', rebuilt)::text;
    FOR i IN 1..cardinality(keys) LOOP
        parsed := replace(parsed, '''' || stem || i || '''', '''' || keys[i] || '''');
    END LOOP;
    RETURN parsed::tsquery;
END $$;
-- Every role may execute the functions. They read no table. The reader parses its query
-- with them, and every login that inserts a document computes its index with them.

-- Stored documents get their identifiers now. This rewrites the table and removes the
-- statistics of the column.
ALTER TABLE ow.documents ALTER COLUMN search_vector
    SET EXPRESSION AS (ow.document_search_vector(title,body));
ANALYZE ow.documents;

-- Each foreign key below is checked once for every row that a purge deletes. Without an
-- index the check reads the whole referencing table.
CREATE INDEX documents_snapshot ON ow.documents(snapshot_id);
CREATE INDEX document_heads_document ON ow.document_heads(document_id);
CREATE INDEX enrichments_document ON ow.enrichments(document_id);
CREATE INDEX assertions_enrichment ON ow.assertions(enrichment_id);
CREATE INDEX assertion_reviews_assertion ON ow.assertion_reviews(assertion_id);
CREATE INDEX domain_observations_document ON ow.domain_observations(document_id);
CREATE INDEX domain_observations_previous ON ow.domain_observations(previous_operation);
CREATE INDEX domain_observations_accepted ON ow.domain_observations(previous_accepted);
-- Run pruning asks for each run whether an earlier one of its source names the same object.
CREATE INDEX collection_runs_body
  ON ow.collection_runs(source_id,raw_sha256,started_at,run_id);
-- The maintenance operator may prune collection run history. Purge deletes no run.
GRANT DELETE ON ow.collection_runs TO ow_purger;

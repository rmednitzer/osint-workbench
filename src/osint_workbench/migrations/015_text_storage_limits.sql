-- Index every text that a document can hold, in bounded time. PostgreSQL refuses a
-- tsvector above 1,048,575 bytes, and its parser and its sort need quadratic time for
-- some texts, which then exceed the statement timeout. This function parses each
-- character once, in pieces of at most 10,000 characters, and stops when the index is
-- full. A character needs less than 8 bytes, so the first piece always fits.
-- The lexeme 'partial index' marks an index that can miss words. The parser splits words
-- at a space, so neither a document nor a search query can produce it.
CREATE FUNCTION ow.document_search_vector(title text, body text) RETURNS tsvector
LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE
    -- The text is not markup. Without this space the parser skips every tag and all text
    -- after <script>, and it reads to the end of the text at every unclosed <!--.
    rest text := replace(coalesce(title,'') || ' ' || body, '<', '< ');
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
-- Every role may execute the function, like the built-in one that it replaces. It reads
-- no table and has only the rights of its caller, so the table grants alone decide who
-- can insert a document. That includes a restore login that does not own the schema.

-- This rewrites the table and removes the statistics of the column.
ALTER TABLE ow.documents ALTER COLUMN search_vector
    SET EXPRESSION AS (ow.document_search_vector(title,body));
ANALYZE ow.documents;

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
          AS partially_indexed_documents;

-- Items of a feed or API page whose content no document can hold.
ALTER TABLE ow.collection_runs ADD COLUMN refused_documents integer NOT NULL DEFAULT 0
    CHECK (refused_documents >= 0);
GRANT SELECT(refused_documents),UPDATE(refused_documents) ON ow.collection_runs TO ow_collector;

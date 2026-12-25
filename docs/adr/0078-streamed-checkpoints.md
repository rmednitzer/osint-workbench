# ADR-0078: Checkpoints are written and read as a stream

Status: ACCEPTED for the reference recovery commands. Date: 2026-12-25.

## Context

A format 2 checkpoint is one JSON document that holds every row and every object, the
objects in base64. `checkpoint` and `restore` held it in memory and stopped at 100,000
rows, 32 MiB of metadata, 64 MiB of objects or a 128 MiB file. A dataset above any of
these had no supported checkpoint, and only a successful checkpoint reported its size.
Every collection run adds a row, so time alone reaches the row ceiling. A restore wrote
objects with `put`, which lists the whole store for each new object: a checkpoint with
4,251 objects took 50 s to restore.

| Alternative | Outcome |
| --- | --- |
| No change | Rejected. A growing installation loses its only recovery point |
| Raise the ceilings | Rejected. Memory grows with the data: a capture of 26 MiB of objects and 18,611 rows used 295 MB |
| One streamed file with lines and raw object bytes | Selected |
| A directory of segments with a manifest | Rejected. It adds names, a promotion of many files and partial states to check, and nothing here needs parallel or resumable transfer |
| `pg_dump` and a copy of the store | Rejected. The two do not share a snapshot, the dump is SQL that a restore executes, and the policy, purge and quarantine rules would run after the data is accepted |
| Keep the digest over a canonical payload | Rejected. The operator cannot check it with a standard tool, and a stream has no payload to sort |
| Write rows to the target before the digest is checked, in one pass | Rejected. A wrong file must be refused before the target is touched |
| Hold the lifecycle lock for the whole capture | Rejected. A preservation hold waits at most 5 s for it |
| Compress or encrypt the file | Rejected. Storage encryption is the operator's, and no new dependency is added |

## Decision

1. Format 3 is a sequence of lines, each one a JSON array: a header with the migration
   history and database identity; for each table a marker and one line for each row as
   `row_to_json` renders it; for each referenced object, in digest order, a line with its
   digest and length followed by its bytes; and a trailer with the counts. New checkpoints
   always use format 3. Format 2 is still read, with its old ceilings.
2. The digest of a format 3 checkpoint is the SHA-256 of the whole file.
3. Restore reads the file twice through one descriptor, and each pass checks the digest of
   what it read. The first pass checks the structure, the object digests, the current
   policy and purged content before the database or the object root is touched. The second
   loads the rows in one transaction, checks provenance and the object set in the
   database, creates the root, writes the objects and commits only after the digest of the
   second pass has matched. An error in either pass is reported as a digest mismatch if the
   file does not have the expected digest.
4. One object, a fetch of at most 64 rows (4 for documents) and the lifecycle policy are
   held in memory. Object digests are compared as one running hash over their sorted
   order, not as two lists. Chunks, quotes and vector spans are compared in the process:
   their rows are read in the order of an index that starts with the document, with
   sorting disabled, and each table fetches a body once for a run of its rows. A
   comparison in SQL reads the whole body for every span: 3,035 chunks of five long
   documents took 24.5 s in one statement, which fails at about 120 such documents.
5. Ceilings: 5,000,000 rows, 16 GiB of file, 16 MiB for one row, the 100,000 objects of
   the evidence store, and the policy ceilings. Capture and restore enforce them with
   `RECOVERY_LIMIT_EXCEEDED`, but a restore refuses a file over 16 GiB as
   `INVALID_RECOVERY_BUNDLE`. The receipt reports the use of each, and `checkpoint
   --measure` reports it without writing a file. A statement over 600 s is
   `RECOVERY_TIMEOUT`.
6. A capture takes a shared advisory lock of its own and `ACCESS SHARE` locks on the
   tables, then releases the shared lifecycle lock. It keeps shared store admission, so
   garbage collection cannot remove an object that the snapshot references. `gc plan` and
   `gc apply` test the capture lock on their own connection, after they take the exclusive
   lifecycle lock and before store admission, and refuse at once. No capture can start
   while they hold that lock, and the test never waits, so the locks form no cycle. A
   migration with pending work refuses at once with `RECOVERY_CAPTURE_RUNNING`.
7. A restore fills its new store through `EvidenceStore.fill_empty`, which requires
   exclusive admission and an empty root, keeps one running count and byte total, and uses
   the same staging, fsync and link steps as `put`. `put` is unchanged. The restoring
   process applies `OW_EVIDENCE_MAX_BYTES`.
8. No schema change. A recovery login needs no new grant.

## Consequences and rollback

- A capture reads each referenced object and each row once and sorts the object
  references in the database. Its `statement_timeout` is 600 s for each statement.
- A purge or a lifecycle change can now commit while a capture runs. The checkpoint holds
  the state of its snapshot, so it can contain content that was purged meanwhile. A
  restore under the newer policy refuses it. Take a new checkpoint after a purge.
- The snapshot keeps `VACUUM` from removing newer dead rows until the capture ends.
- Each restore reads the file twice. The restore transaction holds the data of all tables
  until the last object is written.
- A killed capture leaves a private temporary file beside the target.
- Format 3 restores only at the exact migration history of the checkpoint. The adoption of
  older schemas covers format 2. The next schema version must add adoption of format 3
  checkpoints of core 16, or those checkpoints become unreadable.
- **Rollback.** An earlier release cannot read format 3. Keep the last format 2 checkpoint
  until a format 3 restore was tested. To go back after that, restore with this release and
  take over the database and evidence pair, which an earlier release with the same schema
  can use.

## Verification and limits

`tests/test_checkpoint_stream.py` restores more than 100,000 rows, 100 MiB of objects
and a file above 128 MiB into a fresh PostgreSQL 18 database and compares every row and
object. It counts one fetch of each body for long documents with several chunks, in a
measurement, a capture and a restore. It refuses damaged, reordered and edited files,
runs other commands during a capture and lowers each ceiling. The older recovery tests
restore format 2 layouts of the published pairs through the new reader.

Measured with a superuser as recovery login, PostgreSQL 18 with 1 GiB of memory, on a
4-core VM that ran other work (load 2 to 5). Peak memory is that of the command process.

Spread rows: 30,000 documents, 100,000 collection runs, 348,811 rows, 62,008 objects of
249 MB together, 30,400 policy rows and a 483 MB file.

| Operation | Time | Peak memory |
| --- | --- | --- |
| Capture before this change | refused after 1.6 s | 134 MB |
| `checkpoint --measure` | 19 s | 100 MB |
| Capture | 20 s | 100 MB |
| Restore | 104 s | 137 MB |

Long documents: 200 documents of 1,000,000 characters, 121,200 chunks and 121,200 vectors
of one generation, 243,604 rows, 400 objects of 200 MB together and a 709 MB file.

| Operation | Time | Peak memory |
| --- | --- | --- |
| `checkpoint --measure` | 14 s | 95 MB |
| Capture | 14 s | 95 MB |
| Restore | 149 s | 97 MB |

The capture of the spread rows took 10 s when spans were still compared in SQL, under
other load. Fetching the body of each of the 30,000 documents on its own is the main
added step, so a capture grows with the number of documents. Measured before these
fetches were added, the lifecycle lock was held for at most 0.03 s, a hold during a
capture took 0.04 s, and all rows and objects of the target matched the source, apart
from disabled sources. A format 2 checkpoint with 4,251 objects that the previous code
wrote restored in 7 s, and in 50 s with the previous code, to the same rows and objects.

The command line of `8e93c1d9`, the last version with format 2, was run against this one
on the same synthetic database, with and without the retrieval profile. A format 2 and a
format 3 checkpoint restored to the same rows and objects as its own restore. It refused
the format 3 file and wrote nothing. On the pair restored from format 3 it searched,
imported, ran jobs and wrote a checkpoint.

Not measured: any ceiling at its value, so the time of a restore of 5,000,000 rows or
16 GiB and of its longest statement is unknown; long documents in several retrieval
generations; a recovery login without superuser rights on a large dataset; slow storage;
and a large dataset in the container profile, whose test restores a small checkpoint. The
[receipt](../testing/streamed-checkpoints-acceptance-2026-12-25.json) holds the
hosted runs of `be75b13a`.

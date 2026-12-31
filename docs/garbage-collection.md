# Bounded orphan-object cleanup

This operator-only feature removes old, unreferenced immutable CAS files. It does
not purge document records or derivative history. Objects referenced by retained
snapshots, held/expired/retired records, shared raw feeds or collection state remain
protected. Backups, models and inference receipts are outside its CAS scope. It
establishes neither physical media sanitization nor a right-to-erasure outcome.
See ADR-0022.

## Authority and assumptions

`OW_GC_DSN` must identify a trusted maintenance principal with `ow_lifecycle`
membership and explicit SELECT on `ow.lifecycle_control`, `ow.migrations`,
`ow.snapshots`, `ow.collection_runs`, `ow.collection_state` and, when installed,
`ow.retrieval_migrations`. No runtime role is automatically granted these extra
privileges. The filesystem identity must have read/unlink permission on the
private evidence store and write permission on the private plan/journal parent.
Do not give MCP or ordinary collectors these credentials or filesystem rights.

All application writers, checkpoint/restore operations and lifecycle changes must
use the current cooperative lifecycle barrier. Stop old binaries and independent
SQL/filesystem writers first. A malicious or privileged actor changing directory
entries concurrently is outside this contract; descriptor-relative no-follow IO
and identity/hash checks do not make unlink atomic against such an actor.
The operator must select the matching database/store pair. Dataset and inode
binding detect substitution after planning, not an initially misconfigured pair.

A [checkpoint capture](recovery.md#other-work-during-a-capture) releases the lifecycle
barrier once its snapshot exists and keeps shared store admission to its end. `gc plan`
and `gc apply` then fail at once with `EVIDENCE_STORE_BUSY`.

GC now also takes an exclusive `flock` on the opened store-root directory inode
before its final reference capture. Current ingestion, collection (including 304
reuse) and restore retain shared store admission through metadata commit and
connection close. The fixed acquisition order is database admission, then store
admission. A dead database backend cannot release the process's filesystem lock;
a waiting writer proceeds only after GC releases it, recreating any needed bytes
before accepting metadata. The filesystem wait is bounded to 5 s and reports
`EVIDENCE_STORE_BUSY`. Nested operations reuse only the same instance/thread's
anchored admission; another thread or process must acquire its own lock.

This protocol requires all producers to run the new code and a single authoritative
database/store pair on the supported local Linux filesystem. There is no unlocked
fallback, independent remote-filesystem acceptance or protection from a privileged
writer bypassing admission. Quiesce old processes before upgrade; downgrade while
GC or new acceptance is active is unsupported. See
[ADR-0033](adr/0033-durable-store-admission.md) for the failure model and rollback.

## Review and apply

Set `OW_EVIDENCE_ROOT` externally. Keep plans and journal directories outside the
store and outside Git, with private custody. They contain object hashes and
filesystem identities. Minimum object age defaults to one day and must be between
one hour and 31 days. No download, collection, inference or network-provider action occurs.

```sh
osint-workbench gc plan --file private/cleanup.owgc --operation-id cleanup-001
```

Review the JSON plan's candidates, counts and byte sizes against the intended
private store. Retain the returned payload SHA-256 independently. It hashes the
sorted-key JSON payload, not the envelope's raw file bytes. The hash detects
changed inputs; it is not a signature or an authorization system.

```sh
osint-workbench gc apply --file private/cleanup.owgc \
  --sha256 "$REVIEWED_PLAN_SHA256" --journal private/cleanup-journal
```

Both phases take the exclusive lifecycle barrier before their database snapshot.
Reachability uses **every** raw/text snapshot and every collection-run raw hash,
including historical, failed, retired and held records, plus cached-body pointers. Optional retrieval state
references documents rather than new CAS objects, so inactive generations retain
those documents' evidence too. Unknown schema tables/migration hashes and enabled
row security on reference tables fail closed. A changed reference set or policy
revision requires a new review; adding a hold cannot be silently ignored.

A default `gc plan` inspects at most 10,000 total entries including shard
directories. It fails with `GC_LIMIT_EXCEEDED` if the inventory or the 64 MiB
candidate limit is exceeded. A higher minimum age can reduce the candidate
bytes. It cannot change the inventory size.

All plans allow at most 100,000 distinct database references. Each object is
limited to 20 MiB and each plan envelope to 8 MiB. Unexpected names, staging
leftovers, symlinks, hardlinks, non-regular files, cross-device objects and
integrity failures require investigation. For staging leftovers, follow
[abandoned staging files](#abandoned-staging-files). Recent and future-dated
objects are retained. Plans and receipts are created with mode 0600, journals
with mode 0700, without replacing existing files. The operator controls the
parent directories.

## Plan in batches

For a larger store, add `--batch`. Use a separate private file, review,
independently held digest and journal for every batch. Keep the database and
store paired. Quiesce writes for a stable inventory.

```sh
osint-workbench gc plan --batch --file private/part1.owgc --operation-id cleanup-1
```

Read `more` in the receipt. When true, use the previous file and its reviewed
digest to request the next batch. Repeat the same `--minimum-age-seconds` if
you selected a nondefault age. You can review later batches before applying
earlier ones. The continuation itself never deletes an object.

```sh
osint-workbench gc plan --batch --after-plan private/part1.owgc \
  --sha256 "$PART1_SHA256" --file private/part2.owgc --operation-id cleanup-2
```

Use the usual `gc apply` command separately for each approved file. For example,
the first batch uses only its own digest and journal.

```sh
osint-workbench gc apply --file private/part1.owgc \
  --sha256 "$PART1_SHA256" --journal private/part1-journal
```

Each batch checks names and file metadata for the whole store, up to 100,000
objects plus 256 shard directories. This work repeats under exclusive admission
and has no wall-clock guarantee. A plan selects at most 10,000 entries counting
the selected objects and their distinct shards. It hashes at most 64 MiB of
candidate contents. The first object that would exceed either bound waits for
the next batch. Only selected contents have been verified. See
[ADR-0083](adr/0083-gc-batches.md).

The next plan starts after the last selected digest and keeps the first age
cutoff. A different store, dataset, policy revision or reference set stops
continuation. Reconcile any interrupted apply with its original journal before
replanning. `GC_INVALID_CONTINUATION` can mean a missing input, changed minimum
age, a whole-store plan or a terminal batch. `more: false` means this scan saw
no later eligible object. Files may have changed between calls. After applying
the reviewed batches, start a fresh batch series to check what remains.

Older applications can read the original format 1 plans only. Complete or
reconcile every started format 2 apply before downgrade. Files already removed
remain absent. Use the matching, verified evidence backup if required bytes
must be recovered.

## Abandoned staging files

A writer that is killed while storing an object (out of memory, unit timeout, power
loss) can leave a `.staging-<32 hex>` file in a two-hex shard directory. Until it
is cleared, every new object fails with `EVIDENCE_BUDGET_UNAVAILABLE` and `gc plan`
fails with `GC_UNEXPECTED_ENTRY` or `GC_UNSAFE_OBJECT`. Storing bytes that already
exist still works.

Run the command as the account that owns the store, with `OW_EVIDENCE_ROOT` set. It
needs no database. Choose a new journal directory outside the store. Its parent must
exist, be a directory and not a symbolic link, and be private and durable:

```sh
osint-workbench staging quarantine --journal private/staging-journal
```

For the supervised deployment, the store belongs to the `osint-workbench` account, which
has no home, and `/var/lib/osint-workbench` belongs to root. Create a private parent for
the journals once, then run the command as that account:

```sh
sudo install -d -o osint-workbench -g osint-workbench -m 0700 \
  /var/lib/osint-workbench/staging-journals
# No database credential. Runs as the store owner.
sudo -u osint-workbench env OW_EVIDENCE_ROOT=/var/lib/osint-workbench/evidence \
  /opt/osint-workbench/venv/bin/osint-workbench staging quarantine \
  --journal /var/lib/osint-workbench/staging-journals/journal-001
```

Services may be running and idle, or stopped. The command takes exclusive store
admission, which every writer holds in shared form while its staging file exists. A live
writer therefore keeps its file, and the command fails with `EVIDENCE_STORE_BUSY` after
5 s. Run it again after that writer ends. Stop binaries that predate
[store admission](adr/0033-durable-store-admission.md) and any other program that writes
into the store first.

- A file with one link is copied into the journal and then removed from the store. The
  journal keeps the bytes as `<shard>.staging-<32 hex>`.
- A file that shares its inode with one object in the same shard loses only the staging
  name. The object keeps its content.
- No object is changed or removed, and no permission or owner is changed.

The output gives numeric counts for `unlinked`, `quarantined`,
`quarantined_bytes` and `remaining`. The `refused` field maps each refusal
code to a count. No path is returned. Check both fields below after a run.

- `remaining` counts safe staging files still in the store. A run handles up to
  1,000 files. If more safe entries remain after this batch, use a new journal
  for the next one.
- `refused` is `{}` when nothing was refused. Even with `remaining` equal to
  zero, a nonempty map needs investigation. Preserve the journal and examine
  the reported reasons before retrying.

Only zero remaining files **and** an empty refusal map give `status`
`completed` and exit status 0. Otherwise the result is `incomplete` with exit
status 1. Make a fresh GC plan if needed after resolving all entries.

After a crash or an error, run the same command with the same journal. It continues from
the recorded intent. A journal with a completion receipt only reports again. If the
command reports `STAGING_JOURNAL_INCOMPLETE`, the earlier run stopped before it changed
anything: use a new journal directory.

### Keep the journal until a checkpoint succeeds

A quarantined file can hold the only copy of bytes that the database references.
Before the EVD-3 fix, reuse could accept an object before its directory entry was
durable. A power loss could then keep the staging name and lose the object name.
Current writers verify an existing object's bytes and synchronize both its shard
and the store root before accepting reuse. The [store tests](../tests/test_store_admission.py)
and [ingest tests](../tests/test_integration.py) cover synchronization order and
injected failures. They do not simulate power loss or repair historical loss. A successful
[checkpoint](recovery.md) reads every referenced object. Keep the journal until one
succeeds, then remove it under your retention rules. It is private data.

If a checkpoint fails with `EVIDENCE_UNAVAILABLE`, find out whether the journal holds a
missing object. The `sha256` of each entry in `intent.json` is the name that its bytes
have as an object:

```sh
sudo -u osint-workbench env OW_EVIDENCE_ROOT=/var/lib/osint-workbench/evidence \
  JOURNAL=/var/lib/osint-workbench/staging-journals/journal-001 bash -c '
    jq -r ".payload.entries[] | select(.action == \"quarantine\") | .sha256" \
      "$JOURNAL/intent.json" |
      while read -r sha; do
        test -e "$OW_EVIDENCE_ROOT/${sha:0:2}/$sha" || echo "$sha"
      done'
```

For another store, use its two paths and leave out `sudo -u osint-workbench`.

A digest in the output is not an object in the store. It is a loss only if the database
references it. No supported command puts quarantined bytes back, and nobody may create
or edit a 64-hex object by hand. Keep the journal and the store as they are for
operator reconciliation. The EVD-3 fix does not recover an already missing object.

| Code | Meaning |
| --- | --- |
| `STAGING_STORE_OWNER_REQUIRED` | The account does not own the store root |
| `STAGING_JOURNAL_INSIDE_STORE` | Choose a journal path outside the store |
| `STAGING_JOURNAL_UNSAFE` | The journal is not a directory of this account with permissions 0700. Use a new journal path |
| `STAGING_JOURNAL_PARENT_UNSAFE` | The parent of the journal is missing, a symbolic link or not reachable. Name a real directory |
| `STAGING_JOURNAL_WRITE_FAILED` | The journal filesystem is full, read-only or refuses the account. Fix it and run again with the same journal. After `STAGING_JOURNAL_INCOMPLETE`, use a new one |
| `STAGING_JOURNAL_MISMATCH` | The journal belongs to another command, such as `gc apply`, or its content changed. Check the path. Preserve a changed journal and investigate |
| `STAGING_STORE_CHANGED`, `STAGING_ENTRY_CHANGED` | The store or a file differs from the recorded intent. Preserve both and investigate |
| `STAGING_LIMIT_EXCEEDED` | More directory entries than a store can hold |

### When the command refuses an entry

`refused` counts entries that no writer of this application can have left. They stay
untouched and keep blocking new evidence or garbage collection.

| Code | Entry |
| --- | --- |
| `STAGING_UNEXPECTED_TYPE` | Symbolic link, directory or special file where a file or shard belongs |
| `STAGING_UNEXPECTED_NAME` | Name that is neither a shard, an object nor a staging file |
| `STAGING_UNEXPECTED_OWNER` | Staging file, shard or `.allocation-lock` owned by another account |
| `STAGING_UNEXPECTED_MODE` | Staging file with a mode bit outside 0640, shard without owner read, write and search, or `.allocation-lock` without mode 0600 |
| `STAGING_UNREADABLE` | Staging file that its owner may not read |
| `STAGING_UNEXPECTED_LINK` | Hard link that does not join one staging file to one object in its shard, or a second link to `.allocation-lock` |
| `STAGING_OBJECT_MISMATCH` | The linked object does not match its name |
| `STAGING_UNEXPECTED_SIZE`, `STAGING_CROSS_DEVICE` | Staging file larger than an object or on another filesystem, or `.allocation-lock` with content |

Stop every writer and keep the store as it is until you know where the entry came from.
The following lists every entry that is not a well-formed shard, object or lock file,
with type, link count, inode, owner, mode, size and path. It includes all staging files,
also those that the command accepts. For the supervised deployment:

```sh
sudo -u osint-workbench env -C /var/lib/osint-workbench/evidence \
  find . -mindepth 1 -regextype posix-extended \
  ! \( -type d -regex '\./[0-9a-f]{2}' -user osint-workbench -perm -700 \) \
  ! \( -type f -regex '\./([0-9a-f]{2})/\1[0-9a-f]{62}' -links 1 \) \
  ! \( -type f -path ./.allocation-lock -user osint-workbench -perm 600 -empty -links 1 \) \
  -printf '%y %n %i %u %m %s %p\n'
```

For another store, change the directory and the two owner names. An entry on another
filesystem needs `stat -c '%d %n'` to show.

A foreign entry that you understand can be moved to a private directory outside the
store with `mv -n`. **Never move, edit or remove a 64-hex object by hand**, and never
change permissions only to make the command accept a file. Then run the command again
with a new journal.

## Failure and recovery

Before any unlink, apply rechecks every candidate and durably records an intent
bound to the reviewed plan hash. It then rechecks each file, unlinks it and fsyncs
its shard. A completion receipt is promoted only after all shard fsyncs succeed.
No database records are deleted or modified, and no database rollback can undo
an unlink. Completion counts describe the planned objects made absent, not proof
that this invocation removed every byte or reclaimed physical disk blocks.

After a crash or durability error, retain the plan and original journal and run
the same apply command. Missing candidates are allowed only with that matching
persisted intent. Existing candidates must still match identity and hash. Resume
fsyncs shards even for absent candidates before recording completion. No new
journal may authorize missing files. Corrupt, missing or partially created intent
requires manual investigation; do not fabricate or repair receipts to force a
resume. A changed policy/reference set blocks even a resumed operation. Replan
remaining orphans after investigating the partial outcome; prior unlinks are
already irreversible and do not affect retained database evidence.

Never remove journals merely because an invocation failed. A completion receipt
is historical evidence of the checked operation, not a continuous absence monitor.
The separate [SQL purge](retired-record-purge.md) removes eligible retired records;
it does not extend GC authority. All-copy erasure, backup expiry, automatic staging-file
recovery, distributed coordination, physical storage sanitization and automatic
scheduling remain outstanding.

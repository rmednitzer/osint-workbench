"""Composed native interruption boundaries; no power-loss or wire-loss claim."""

import hashlib
import json
import os
import re
import select
import selectors
import signal
import stat
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

import osint_workbench
from osint_workbench.contracts import DocumentInput
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService
from tests.test_retrieval_consistency import _DatabaseRelay

pytestmark = pytest.mark.integration
SOURCE, KEY, TITLE = "acq22-source", "same-item", "Synthetic interruption"
TEXT_A, TEXT_B = "Synthetic original evidence.", "Synthetic revised evidence."
HELPER = Path(__file__).with_name("interruption_process_fixture.py")


class _Private(dict):
    """Keep disposable logins out of pytest's argument and local-variable displays."""

    def __repr__(self):
        return "<private test settings>"


@pytest.fixture
def connections(request):
    # A direct databases argument would expose the unwrapped role mapping in a traceback.
    writer, reader, roles = request.getfixturevalue("databases")
    return writer, reader, _Private(roles)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def raw(text):
    return (
        '<rss version="2.0"><channel><title>Synthetic</title><item>'
        f"<guid>{KEY}</guid><title>{TITLE}</title><description>{text}</description>"
        "</item></channel></rss>"
    ).encode()


def expected(text):
    raw_sha, text_sha = sha(raw(text)), sha(text.encode())
    snapshot = sha(json.dumps([SOURCE, raw_sha, text_sha, "feedparser-html/4"]).encode())
    document = sha(json.dumps([SOURCE, sha(KEY.encode()), snapshot, TITLE, None]).encode())
    return {
        "raw": raw_sha,
        "text": text_sha,
        "snapshot": snapshot,
        "document": document,
    }


def _processes():
    rows = {}
    for path in Path("/proc").iterdir():
        if not path.name.isdigit():
            continue
        try:
            value = (path / "stat").read_text()
            fields = value[value.rfind(")") + 2 :].split()
            rows[int(path.name)] = {
                "pid": int(path.name),
                "ppid": int(fields[1]),
                "group": int(fields[2]),
                "session": int(fields[3]),
                "start": fields[19],
                "uid": path.stat().st_uid,
            }
        except (FileNotFoundError, ProcessLookupError):
            continue
    return rows


class _Child:
    """Private pipes and a proven new process group; retain real bounded output."""

    def __init__(self, command, env, cwd, pass_fds=()):
        if not __debug__:
            raise RuntimeError("interruption tests require active identity assertions")
        self._passwords = tuple(
            password.encode()
            for key, value in env.items()
            if key.endswith("_DSN") and (password := conninfo_to_dict(value).get("password"))
        )
        self.process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            pass_fds=pass_fds,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.identity = None
        self.observed = {}
        self.streams = {"stdout": bytearray(), "stderr": bytearray()}

    def bind(self):
        deadline = time.monotonic() + 3
        while self.process.pid not in _processes():
            assert self.process.poll() is None and time.monotonic() < deadline
        identity = _processes()[self.process.pid]
        assert identity["uid"] == os.getuid()
        assert identity["group"] == identity["session"] == self.process.pid
        self.identity = identity
        self.observed[self.process.pid] = identity

    def _group(self, *, sole=False):
        assert self.identity is not None, "unproven live child; outer custody HOLD"
        rows = _processes()
        if self.process.pid in rows:
            assert (
                rows[self.process.pid]["group"]
                == rows[self.process.pid]["session"]
                == self.process.pid
            )
        owned = set(self.observed)
        for _ in range(32):
            found = {pid for pid, row in rows.items() if row["ppid"] in owned}
            if found <= owned:
                break
            owned |= found
        else:
            raise AssertionError("owned process tree exceeded bound")
        for pid in owned:
            if pid not in rows:
                continue
            row = rows[pid]
            assert row["uid"] == os.getuid()
            if pid in self.observed:
                assert self.observed[pid]["start"] == row["start"], "owned PID reused; HOLD"
            self.observed[pid] = row
        live = {pid: rows[pid] for pid in self.observed if pid in rows}
        groups = {row["group"] for row in live.values()}
        for group in groups:
            assert group != os.getpgrp()
            members = {pid for pid, row in rows.items() if row["group"] == group}
            assert members <= set(live), "unknown process group member; HOLD"
        if sole:
            assert set(live) == {self.process.pid}, "unexpected native child at barrier"
        return live

    def _signal(self, action):
        # This context is the only waiter. An unreaped direct child keeps its
        # PID. Never signal a descendant or a group from an earlier snapshot.
        if self.process.poll() is not None:
            raise AssertionError("owned child already exited")
        self._group(sole=True)
        self.process.send_signal(action)

    def kill_at_boundary(self):
        self._signal(signal.SIGKILL)
        self.finish(10)
        assert self.process.returncode == -signal.SIGKILL
        if any(self.streams.values()):
            raise AssertionError("unexpected child output at interruption")

    def finish(self, timeout=45):
        selector = selectors.DefaultSelector()
        for name in self.streams:
            selector.register(getattr(self.process, name), selectors.EVENT_READ, name)
        deadline = time.monotonic() + timeout
        try:
            while selector.get_map():
                self._group()
                assert time.monotonic() < deadline, "owned command output deadline exceeded"
                for key, _ in selector.select(0.1):
                    chunk = os.read(key.fd, 8192)
                    if not chunk:
                        selector.unregister(key.fileobj)
                    else:
                        target = self.streams[key.data]
                        assert len(target) + len(chunk) <= 65536, (
                            "owned command output cap exceeded"
                        )
                        target.extend(chunk)
            self.process.wait(timeout=max(0.1, deadline - time.monotonic()))
        finally:
            selector.close()

    def response(self, *, code=0, channel="stdout", timeout=45):
        self.finish(timeout)
        assert self.process.returncode == code
        # Test failures must not copy a child's raw diagnostics into a public run.
        if any(data for name, data in self.streams.items() if name != channel):
            raise AssertionError("output on unexpected child stream")
        try:
            result = json.loads(self.streams[channel])
        except (ValueError, RecursionError):
            raise AssertionError("child did not return valid JSON") from None
        if any(secret in json.dumps(result).encode() for secret in self._passwords):
            del result
            raise AssertionError("test credential in child response")
        return result

    def close(self):
        try:
            if self.identity is None:
                # An exited Popen child is safely reaped. A live child whose
                # identity was never proven must be reconciled by the outer
                # isolated qualifier, never signalled by guessed PID/group.
                assert self.process.poll() is not None, "unproven live child; outer custody HOLD"
                self.process.wait(timeout=1)
                return
            for action, timeout in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
                live = self._group()
                if not live:
                    break
                deadline = time.monotonic() + timeout
                sent = False
                while live and time.monotonic() < deadline:
                    # Let a bounded parser or encoder finish under its parent's
                    # supervision. Uncertain descendants fail the cleanup check.
                    if not sent and set(live) == {self.process.pid} and self.process.poll() is None:
                        self._signal(action)
                        sent = True
                    time.sleep(0.02)
                    self.process.poll()
                    live = self._group()
            self.process.poll()
            assert self.process.returncode is not None and not self._group(), (
                "owned descendant custody HOLD"
            )
        finally:
            self.process.stdout.close()
            self.process.stderr.close()


@contextmanager
def _owned(command, env, cwd, pass_fds=()):
    child = _Child(command, env, cwd, pass_fds)
    try:
        child.bind()
        yield child
    finally:
        child.close()


def _environment(roles, store, tmp_path, *, label, endpoint=None):
    env = _Private(
        PATH=os.environ["PATH"],
        HOME=str(tmp_path),
        PYTHONDONTWRITEBYTECODE="1",
        OW_EVIDENCE_ROOT=str(store.root),
        OW_COLLECTOR_DSN=make_conninfo(roles["collector"], application_name=label),
        OW_WRITER_DSN=make_conninfo(roles["writer"], application_name=label),
        OW_READER_DSN=roles["reader"],
        OW_GC_DSN=roles["admin"],
        OW_INFERENCE_LOCK=str(tmp_path / "inference.lock"),
    )
    if endpoint is not None:
        env["OW_READER_DSN"] = make_conninfo(
            roles["reader"],
            host=endpoint[0],
            hostaddr=endpoint[0],
            port=str(endpoint[1]),
            connect_timeout=2,
        )
    assert "OW_ENCODER_MANIFEST" not in env and "OW_RERANKER_MANIFEST" not in env
    return env


def _credentials(env, *selected):
    return _Private(
        (key, value) for key, value in env.items() if not key.endswith("_DSN") or key in selected
    )


def _cli(env, tmp_path, *arguments, timeout=45, expected_code=0):
    command = [
        sys.executable,
        "-I",
        "-B",
        "-m",
        "osint_workbench.cli",
        *map(str, arguments),
    ]
    required = {
        "index": ("OW_WRITER_DSN",),
        "search": ("OW_READER_DSN",),
        "gc": ("OW_GC_DSN",),
        "staging": (),
    }[arguments[0]]
    with _owned(command, _credentials(env, *required), tmp_path) as child:
        return child.response(
            code=expected_code,
            channel="stdout" if expected_code == 0 else "stderr",
            timeout=timeout,
        )


def _normal_collect(env, tmp_path, config, body_file, label):
    observation = tmp_path / (label + ".json")
    command = [
        sys.executable,
        "-I",
        "-B",
        str(HELPER.with_name("collector_process_fixture.py")),
        str(config),
        str(body_file),
        str(observation),
    ]
    with _owned(command, _credentials(env, "OW_COLLECTOR_DSN"), tmp_path) as child:
        [result] = child.response()
    assert result["source_id"] == SOURCE and result["status"] == "success"
    observed = json.loads(observation.read_text())
    assert observed["pid"] == child.process.pid
    assert observed["origin"] == osint_workbench.__file__
    assert observed["parser_origin"] == str(
        Path(osint_workbench.__file__).with_name("feed_parser.py")
    )
    assert observed["requests"] == observed["backend_calls"] == 1
    return result


def _boundary(fd):
    data = bytearray()
    deadline = time.monotonic() + 60
    while not data.endswith(b"\n"):
        assert time.monotonic() < deadline
        if not select.select([fd], [], [], 0.1)[0]:
            continue
        chunk = os.read(fd, 1)
        assert chunk and len(data) < 4096
        data.extend(chunk)
    return json.loads(data)


def _ledger(roles):
    with psycopg.connect(roles["admin"]) as conn:
        return conn.execute(
            "SELECT run_id::text,status,error_code,accepted_documents,raw_sha256,"
            "finished_at IS NOT NULL FROM ow.collection_runs WHERE "
            "source_id=%s ORDER BY started_at,run_id",
            (SOURCE,),
        ).fetchall()


def _source_state(roles):
    with psycopg.connect(roles["admin"]) as conn:
        return conn.execute(
            "SELECT s.last_success,s.last_error,c.etag,c.last_modified,c.raw_sha256 "
            "FROM ow.sources s JOIN ow.collection_state c USING(source_id) WHERE source_id=%s",
            (SOURCE,),
        ).fetchone()


def _backend_released(roles, label, backend):
    deadline = time.monotonic() + 10
    while True:
        with psycopg.connect(roles["admin"]) as conn:
            live = conn.execute(
                "SELECT pid FROM pg_stat_activity WHERE pid=%s AND application_name=%s",
                (backend, label),
            ).fetchall()
            if not live:
                assert conn.execute(
                    "SELECT pg_try_advisory_lock(hashtextextended(%s,418287406))",
                    (SOURCE,),
                ).fetchone() == (True,)
                assert conn.execute(
                    "SELECT pg_advisory_unlock(hashtextextended(%s,418287406))",
                    (SOURCE,),
                ).fetchone() == (True,)
                return
        assert time.monotonic() < deadline, "owned collector backend or source lock survived"
        time.sleep(0.02)


def _inventory(store):
    objects, staging, facts = {}, {}, {}
    for path in store.root.rglob("*"):
        info = path.lstat()
        assert not stat.S_ISLNK(info.st_mode)
        if stat.S_ISDIR(info.st_mode):
            continue
        assert stat.S_ISREG(info.st_mode) and info.st_size <= 8192
        if path.name == ".allocation-lock":
            assert path.parent == store.root and info.st_size == 0
            continue
        assert len(facts) < 16
        content = path.read_bytes()
        facts[str(path.relative_to(store.root))] = {
            "device": info.st_dev,
            "inode": info.st_ino,
            "links": info.st_nlink,
            "size": info.st_size,
            "sha256": sha(content),
        }
        if path.name.startswith(".staging-"):
            assert re.fullmatch(r"\.staging-[0-9a-f]{32}", path.name) and info.st_nlink == 1
            staging[path.name] = content
        else:
            assert re.fullmatch(r"[0-9a-f]{64}", path.name) and path.parent.name == path.name[:2]
            assert info.st_nlink == 1 and sha(content) == path.name
            objects[path.name] = content
    return objects, staging, facts


def _references(roles):
    with psycopg.connect(roles["admin"]) as conn:
        return {
            row[0]
            for row in conn.execute(
                "SELECT raw_sha256 FROM ow.snapshots UNION SELECT text_sha256 FROM ow.snapshots "
                "UNION SELECT raw_sha256 FROM ow.collection_runs WHERE raw_sha256 IS NOT NULL "
                "UNION SELECT raw_sha256 FROM ow.collection_state WHERE raw_sha256 IS NOT NULL"
            ).fetchall()
        }


def _accepted(roles, service, *, b_committed):
    versions = [expected(TEXT_A)] + ([expected(TEXT_B)] if b_committed else [])
    texts = [TEXT_A] + ([TEXT_B] if b_committed else [])
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute(
            "SELECT snapshot_id,raw_sha256,text_sha256 FROM ow.snapshots ORDER BY snapshot_id"
        ).fetchall() == sorted((v["snapshot"], v["raw"], v["text"]) for v in versions)
        assert conn.execute(
            "SELECT document_id,external_key,snapshot_id,body FROM "
            "ow.documents ORDER BY document_id"
        ).fetchall() == sorted(
            (v["document"], sha(KEY.encode()), v["snapshot"], text)
            for v, text in zip(versions, texts, strict=True)
        )
        assert conn.execute("SELECT document_id FROM ow.document_heads").fetchall() == [
            (versions[-1]["document"],)
        ]
        jobs = conn.execute(
            "SELECT job_id::text,kind,dedup_key,payload,status,attempt FROM "
            "ow.jobs ORDER BY dedup_key"
        ).fetchall()
        assert [row[1:] for row in jobs] == sorted(
            (
                "document.accepted",
                v["document"],
                {"document_id": v["document"], "snapshot_id": v["snapshot"]},
                "ready",
                0,
            )
            for v in versions
        )
    for version, text in zip(versions, texts, strict=True):
        value = service.document(version["document"])
        assert value["integrity"] == "verified" and value["text"] == text
        assert value["snapshot_id"] == version["snapshot"]
    for word, present in (("original", not b_committed), ("revised", b_committed)):
        expected_hits = (
            [
                {
                    "document_id": versions[-1]["document"],
                    "snapshot_id": versions[-1]["snapshot"],
                }
            ]
            if present
            else []
        )
        assert service.search(word, view="references")["results"] == expected_hits
    return jobs


@pytest.mark.parametrize("fault", ["raw-link", "item-before", "item-ack", "final-after"])
def test_collector_interruption_reconciles_distinct_attempts(connections, tmp_path, fault):
    _, reader, roles = connections
    store = EvidenceStore(tmp_path / "objects")
    config = tmp_path / "sources.json"
    config.write_text(
        json.dumps(
            {
                "sources": [
                    {
                        "source_id": SOURCE,
                        "url": "http://replay.fixture.invalid/feed",
                        "poll_seconds": 60,
                    }
                ]
            }
        )
    )
    files = {}
    for name, text in (("A", TEXT_A), ("B", TEXT_B)):
        files[name] = tmp_path / (name + ".rss")
        files[name].write_bytes(raw(text))
    env = _environment(roles, store, tmp_path, label="acq22-seed")
    seed = _normal_collect(env, tmp_path, config, files["A"], "seed")
    assert seed["document_ids"] == [expected(TEXT_A)["document"]]
    state_a = _source_state(roles)
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    _accepted(roles, service, b_committed=False)
    entered, sender = os.pipe()
    receive, release = os.pipe()
    fault_read, fault_write = os.pipe()
    fault_receive, fault_release = os.pipe()
    descriptors = {
        entered,
        sender,
        receive,
        release,
        fault_read,
        fault_write,
        fault_receive,
        fault_release,
    }
    label = "acq22-" + fault
    env = _environment(roles, store, tmp_path, label=label)
    command = [
        sys.executable,
        "-I",
        "-B",
        str(HELPER),
        "collect",
        "--fault",
        fault,
        "--config",
        str(config),
        "--raw",
        str(files["B"]),
        "--observation",
        str(tmp_path / "trial.json"),
        "--admitted",
        str(sender),
        "--admit-release",
        str(receive),
        "--boundary",
        str(fault_write),
        "--boundary-release",
        str(fault_receive),
    ]
    try:
        with _owned(
            command,
            _credentials(env, "OW_COLLECTOR_DSN"),
            tmp_path,
            (sender, receive, fault_write, fault_receive),
        ) as child:
            for fd in (sender, receive, fault_write, fault_receive):
                os.close(fd)
                descriptors.remove(fd)
            assert select.select([entered], [], [], 10)[0] and os.read(entered, 1) == b"r"
            admitted_rows = _ledger(roles)
            assert len(admitted_rows) == 2
            [trial] = [row for row in admitted_rows if row[0] != seed["run_id"]]
            r1 = trial[0]
            assert trial[1:] == ("running", None, 0, None, False) and r1 != seed["run_id"]
            with psycopg.connect(roles["admin"]) as conn:
                [(backend,)] = conn.execute(
                    "SELECT pid FROM pg_stat_activity WHERE application_name=%s",
                    (label,),
                ).fetchall()
                assert not conn.execute(
                    "SELECT pg_try_advisory_lock(hashtextextended(%s,418287406))",
                    (SOURCE,),
                ).fetchone()[0]
            os.write(release, b"g")
            observed = _boundary(fault_read)
            assert observed["phase"] == fault and observed["pid"] == child.process.pid
            if fault != "raw-link":
                assert observed["run_id"] == r1 and observed["backend_pid"] == backend
            b_committed = fault in ("item-ack", "final-after")
            if fault == "item-ack":
                assert child.response(code=1) == [
                    {
                        "source_id": SOURCE,
                        "status": "failed",
                        "error": "COLLECT_BACKEND_FAILURE",
                    }
                ]
            else:
                _accepted(roles, service, b_committed=b_committed)
                if fault == "raw-link":
                    objects, staged, inventory = _inventory(store)
                    assert staged == {observed["staging"]: raw(TEXT_B)}
                    item = inventory[expected(TEXT_B)["raw"][:2] + "/" + observed["staging"]]
                    assert (
                        item["inode"] == observed["staging_inode"]
                        and item["device"] == observed["device"]
                    )
                    assert expected(TEXT_B)["raw"] not in objects
                before_kill = {row[0]: row[1:] for row in _ledger(roles)}[r1]
                if fault == "final-after":
                    assert before_kill == (
                        "succeeded",
                        None,
                        1,
                        expected(TEXT_B)["raw"],
                        True,
                    )
                    settled = _source_state(roles)
                    assert settled[0] >= state_a[0] and settled[1] is None
                    assert settled[4] == expected(TEXT_B)["raw"]
                else:
                    assert before_kill == ("running", None, 0, None, False)
                child.kill_at_boundary()
            trial_before_replay = {row[0]: row[1:] for row in _ledger(roles)}[r1]
            if fault == "item-ack":
                assert trial_before_replay == (
                    "failed",
                    "COLLECT_BACKEND_FAILURE",
                    1,
                    expected(TEXT_B)["raw"],
                    True,
                )
            identity = child.identity
        _backend_released(roles, label, backend)
    finally:
        for fd in descriptors:
            os.close(fd)
    jobs_before = _accepted(roles, service, b_committed=b_committed)
    objects, staged, before_inventory = _inventory(store)
    versions = [expected(TEXT_A), expected(TEXT_B)]
    a_objects = {versions[0]["raw"]: raw(TEXT_A), versions[0]["text"]: TEXT_A.encode()}
    b_objects = {versions[1]["raw"]: raw(TEXT_B), versions[1]["text"]: TEXT_B.encode()}
    assert objects == (a_objects if fault == "raw-link" else a_objects | b_objects)
    assert _references(roles) <= set(objects)
    if fault != "final-after":
        assert _source_state(roles)[0] == state_a[0]
        assert _source_state(roles)[2:] == state_a[2:]
        assert _source_state(roles)[1] == (
            "COLLECT_BACKEND_FAILURE" if fault == "item-ack" else state_a[1]
        )
    else:
        assert _source_state(roles)[4] == versions[1]["raw"]
        assert _ledger(roles)[1][1:] == ("succeeded", None, 1, versions[1]["raw"], True)
    if fault == "raw-link":
        journal = tmp_path / "staging-journal"
        cleared = _cli(env, tmp_path, "staging", "quarantine", "--journal", journal)
        assert cleared["status"] == "completed" and cleared["quarantined"] == 1
        assert cleared["unlinked"] == 0 and not cleared["resumed"]
        assert cleared["quarantined_bytes"] == len(raw(TEXT_B))
        assert cleared["remaining"] == 0
        assert cleared["refused"] == {}
        [entry] = json.loads((journal / "intent.json").read_text())["payload"]["entries"]
        assert entry["action"] == "quarantine" and entry["sha256"] == versions[1]["raw"]
        assert (journal / (entry["shard"] + entry["name"])).read_bytes() == raw(TEXT_B)
        assert (journal / "complete.json").is_file() and not _inventory(store)[1]
    elif fault == "item-before":
        assert set(objects) - _references(roles) == set(b_objects)
        plan = tmp_path / "before.owgc"
        receipt = _cli(
            env,
            tmp_path,
            "gc",
            "plan",
            "--file",
            plan,
            "--operation-id",
            "acq22-before",
            "--minimum-age-seconds",
            3600,
        )
        assert receipt["objects"] == 0
        payload = json.loads(plan.read_text())["payload"]
        assert payload["minimum_age_seconds"] == 3600 and payload["objects"] == []
        assert _inventory(store)[2] == before_inventory
    replay = _normal_collect(env, tmp_path, config, files["B"], "replay")
    r2 = replay["run_id"]
    assert len({seed["run_id"], r1, r2}) == 3 and replay["document_ids"] == [
        versions[1]["document"]
    ]
    expected_trial = {
        "raw-link": ("interrupted", "COLLECTOR_LOST", 0, None, True),
        "item-before": ("interrupted", "COLLECTOR_LOST", 0, None, True),
        "item-ack": ("failed", "COLLECT_BACKEND_FAILURE", 1, versions[1]["raw"], True),
        "final-after": ("succeeded", None, 1, versions[1]["raw"], True),
    }[fault]
    runs = {row[0]: row[1:] for row in _ledger(roles)}
    assert len(runs) == 3 and runs[r1] == expected_trial
    assert runs[r2] == ("succeeded", None, 1, versions[1]["raw"], True)
    jobs_after = _accepted(roles, service, b_committed=True)
    assert all(row in jobs_after for row in jobs_before)
    assert _inventory(store)[:2] == (a_objects | b_objects, {})
    assert set(a_objects | b_objects) == _references(roles)
    if fault == "item-before":
        after = tmp_path / "after.owgc"
        assert (
            _cli(
                env,
                tmp_path,
                "gc",
                "plan",
                "--file",
                after,
                "--operation-id",
                "acq22-after",
                "--minimum-age-seconds",
                3600,
            )["objects"]
            == 0
        )
        assert json.loads(after.read_text())["payload"]["objects"] == []
    assert not (tmp_path / "inference.lock.unknown").exists()
    (tmp_path / "interruption-receipt.json").write_text(
        json.dumps(
            {
                "fault": fault,
                "seed": seed["run_id"],
                "R1": r1,
                "R2": r2,
                "R1_before_replay": trial_before_replay,
                "R1_final_ledger": runs[r1],
                "boundary": observed,
                "owned_identity": identity,
                "CAS_before": before_inventory,
                "fresh_orphans_selected_by_GC": False,
                "GC_minimum_age_seconds": 3600,
                "claim": (
                    "API acknowledgement fault only; no database wire-loss or power-loss claim"
                ),
            },
            indent=2,
        )
    )


def _index_document(writer, store, *, external, title, text, source):
    digest = sha(text.encode())
    snapshot = sha(json.dumps([source, digest, digest, "text/1"]).encode())
    document = sha(json.dumps([source, sha(external.encode()), snapshot, title, None]).encode())
    assert (
        writer.ingest(
            DocumentInput(source_id=source, external_id=external, title=title, text=text),
            text.encode(),
            store,
        )
        == document
    )
    return {"document_id": document, "snapshot_id": snapshot, "text": text}


def _index_state(roles):
    with psycopg.connect(roles["admin"]) as conn:
        return {
            "active": conn.execute(
                "SELECT generation_id::text FROM ow.retrieval_active"
            ).fetchall(),
            "generations": conn.execute(
                "SELECT generation_id::text,status,error_code FROM "
                "ow.retrieval_generations ORDER BY generation_id"
            ).fetchall(),
            "members": conn.execute(
                "SELECT generation_id::text,document_id FROM ow.retrieval_members "
                "ORDER BY generation_id,document_id"
            ).fetchall(),
            "vectors": [
                (row[:-1] + (json.loads(row[-1]),))
                for row in conn.execute(
                    "SELECT "
                    "generation_id::text,document_id,ordinal,start_offset,end_offset,t"
                    "ext_sha256,dimensions,embedding::text FROM ow.retrieval_vectors "
                    "ORDER BY generation_id,document_id,ordinal"
                ).fetchall()
            ],
            "exclusions": conn.execute(
                "SELECT generation_id::text,document_id,reason FROM "
                "ow.retrieval_exclusions ORDER BY generation_id,document_id"
            ).fetchall(),
        }


def _expected_vectors(generation, ordered):
    return [
        (
            generation,
            row["document_id"],
            0,
            0,
            len(row["text"]),
            sha(row["text"].encode()),
            3,
            [1, 0, 0] if row["text"] == "storage disk" else [0, 1, 0],
        )
        for row in ordered
    ]


def test_interrupted_index_build_keeps_partial_generation_inactive(
    connections, encoder_bundle, tmp_path, monkeypatch
):
    if os.environ.get("OW_TEST_RETRIEVAL") != "1":
        pytest.skip("retrieval profile unavailable; native interruption NOT VERIFIED")
    writer, reader, roles = connections
    store = EvidenceStore(tmp_path / "objects")
    storage = _index_document(
        writer,
        store,
        external="storage",
        title="Storage fixture",
        text="storage disk",
        source="acq22-index",
    )
    patch = _index_document(
        writer,
        store,
        external="patch",
        title="Patch fixture",
        text="vulnerability patch",
        source="acq22-index",
    )
    ordered = sorted([storage, patch], key=lambda row: row["document_id"])
    manifest = tmp_path / "encoder.json"
    manifest.write_text(encoder_bundle.manifest.model_dump_json())
    items = tmp_path / "authored-items.json"
    items.write_text(json.dumps(ordered))
    env = _environment(roles, store, tmp_path, label="acq22-index")
    monkeypatch.setenv("OW_INFERENCE_LOCK", env["OW_INFERENCE_LOCK"])
    g1 = _cli(env, tmp_path, "index", "build", "--manifest", manifest, timeout=120)["generation_id"]
    assert _cli(env, tmp_path, "index", "activate", "--manifest", manifest, "--generation", g1) == {
        "generation_id": g1,
        "status": "active",
    }
    service = ReadService(reader, EvidenceStore(store.root, read_only=True), encoder=encoder_bundle)
    citations = [
        {"document_id": row["document_id"], "snapshot_id": row["snapshot_id"]}
        for row in (storage, patch)
    ]
    baseline = service.search("storage", view="references")
    assert (
        baseline["generation_id"] == g1
        and baseline["strategy"] == "hybrid-exact"
        and not baseline["degraded"]
    )
    assert baseline["results"] == citations
    initial = _index_state(roles)
    assert initial["vectors"] == _expected_vectors(g1, ordered) and initial["exclusions"] == []
    read, write = os.pipe()
    receive, release = os.pipe()
    fds = {read, write, receive, release}
    command = [
        sys.executable,
        "-I",
        "-B",
        str(HELPER),
        "index",
        "--manifest",
        str(manifest),
        "--items",
        str(items),
        "--boundary",
        str(write),
        "--boundary-release",
        str(receive),
    ]
    try:
        with _owned(
            command, _credentials(env, "OW_WRITER_DSN"), tmp_path, (write, receive)
        ) as child:
            for fd in (write, receive):
                os.close(fd)
                fds.remove(fd)
            observed = _boundary(read)
            g2 = observed["generation_id"]
            assert (
                observed["phase"] == "index-second"
                and observed["pid"] == child.process.pid
                and g2 != g1
            )
            partial = _index_state(roles)
            assert partial["active"] == [(g1,)]
            assert (g2, "building", None) in partial["generations"]
            assert [row for row in partial["members"] if row[0] == g2] == [
                (g2, ordered[0]["document_id"])
            ]
            assert [row for row in partial["vectors"] if row[0] == g2] == _expected_vectors(
                g2, ordered[:1]
            )
            assert [row for row in partial["vectors"] if row[0] == g1] == initial["vectors"]
            assert partial["exclusions"] == []
            assert service.search("storage", view="references") == baseline
            assert not (tmp_path / "inference.lock.unknown").exists()
            child.kill_at_boundary()
        deadline = time.monotonic() + 10
        while True:
            with psycopg.connect(roles["admin"]) as conn:
                if not conn.execute(
                    "SELECT 1 FROM pg_stat_activity WHERE pid=%s AND "
                    "application_name='acq22-index'",
                    (observed["backend_pid"],),
                ).fetchone():
                    break
            assert time.monotonic() < deadline, "index backend survived owned process"
            time.sleep(0.02)
    finally:
        for fd in fds:
            os.close(fd)
    assert _index_state(roles) == partial
    assert _cli(
        env,
        tmp_path,
        "index",
        "activate",
        "--manifest",
        manifest,
        "--generation",
        g2,
        expected_code=1,
    ) == {"error": "INCOMPATIBLE_GENERATION"}
    assert (
        _index_state(roles) == partial and service.search("storage", view="references") == baseline
    )
    g3_result = _cli(env, tmp_path, "index", "build", "--manifest", manifest, timeout=120)
    g3 = g3_result["generation_id"]
    assert len({g1, g2, g3}) == 3 and g3_result["documents"] == g3_result["chunks"] == 2
    ready = _index_state(roles)
    assert (
        ready["active"] == [(g1,)]
        and (g2, "building", None) in ready["generations"]
        and (g3, "ready", None) in ready["generations"]
    )
    assert [row[1] for row in ready["members"] if row[0] == g3] == [
        row["document_id"] for row in ordered
    ]
    assert [row for row in ready["vectors"] if row[0] == g3] == _expected_vectors(g3, ordered)
    assert [row for row in ready["vectors"] if row[0] == g1] == initial["vectors"]
    assert [row for row in ready["vectors"] if row[0] == g2] == _expected_vectors(g2, ordered[:1])
    assert ready["exclusions"] == []
    assert service.search("storage", view="references") == baseline
    _cli(env, tmp_path, "index", "activate", "--manifest", manifest, "--generation", g3)
    switched = service.search("storage", view="references")
    assert switched == {**baseline, "generation_id": g3}
    assert [row for row in _index_state(roles)["members"] if row[0] == g2] == [
        (g2, ordered[0]["document_id"])
    ]
    for item in ordered:
        assert service.document(item["document_id"])["text"] == item["text"]
    assert not (tmp_path / "inference.lock.unknown").exists()
    (tmp_path / "index-interruption-receipt.json").write_text(
        json.dumps(
            {
                "G1": g1,
                "G2_partial": g2,
                "G3_new_ready": g3,
                "boundary": observed,
                "partial": partial,
                "active_after_explicit_activate": switched["generation_id"],
                "partial_generation_resumed_or_removed": False,
            },
            indent=2,
        )
    )


def test_cli_lexical_outage_is_unavailable_and_same_endpoint_recovers(connections, tmp_path):
    writer, _, roles = connections
    store = EvidenceStore(tmp_path / "objects")
    item = _index_document(
        writer,
        store,
        external="positive",
        title="Outage fixture",
        text="storage disk",
        source="acq22-outage",
    )
    citation = {"document_id": item["document_id"], "snapshot_id": item["snapshot_id"]}
    with _DatabaseRelay(roles["reader"]) as relay:
        endpoint = relay.endpoint
        env = _environment(roles, store, tmp_path, label="acq22-outage", endpoint=endpoint)
        reader_digest = sha(env["OW_READER_DSN"].encode())
        positive = _cli(env, tmp_path, "search", "disk", "--view", "references", timeout=20)
        empty = _cli(
            env,
            tmp_path,
            "search",
            "nomatchsentinel",
            "--view",
            "references",
            timeout=20,
        )
        assert positive["strategy"] == empty["strategy"] == "lexical"
        assert positive["results"] == [citation] and empty["results"] == []
        available = relay.counts()
        assert available[0] > 0 and available[2] > 0
        relay.refusing.set()
        try:
            unavailable = _cli(
                env,
                tmp_path,
                "search",
                "disk",
                "--view",
                "references",
                timeout=20,
                expected_code=1,
            )
            assert unavailable == {"error": "BACKEND_UNAVAILABLE"}
            rejected = relay.counts()
            assert rejected[1] > available[1] and rejected[0] == available[0]
        finally:
            relay.refusing.clear()
        same_reader = sha(env["OW_READER_DSN"].encode()) == reader_digest
        assert relay.endpoint == endpoint and same_reader
        assert _cli(env, tmp_path, "search", "disk", "--view", "references", timeout=20) == positive
        assert (
            _cli(
                env,
                tmp_path,
                "search",
                "nomatchsentinel",
                "--view",
                "references",
                timeout=20,
            )
            == empty
        )
        recovered = relay.counts()
        assert recovered[0] > rejected[0] and recovered[2] > rejected[2]
    (tmp_path / "outage-receipt.json").write_text(
        json.dumps(
            {
                "endpoint_reused": True,
                "available": available,
                "refused": rejected,
                "recovered": recovered,
                "positive_citation": citation,
                "empty_is_lexical": True,
                "outage_is_empty_success": False,
            },
            indent=2,
        )
    )

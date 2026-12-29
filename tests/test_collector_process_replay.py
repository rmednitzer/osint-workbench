"""Independent CLI processes compose source exclusion, immutable replay and updates."""

import hashlib
import json
import os
import select
import subprocess
import sys
from collections import Counter
from pathlib import Path

import psycopg
import pytest

import osint_workbench
from osint_workbench.evidence import EvidenceStore
from osint_workbench.service import ReadService

pytestmark = pytest.mark.integration
SOURCE, KEY, TITLE = "acq21-source", "same-item", "Synthetic replay"
TEXT_A, TEXT_B = "Synthetic original evidence.", "Synthetic revised evidence."


def raw(text):
    return (
        '<rss version="2.0"><channel><title>Synthetic</title><item>'
        f"<guid>{KEY}</guid><title>{TITLE}</title><description>{text}</description>"
        "</item></channel></rss>"
    ).encode()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def expected(text):
    # Independent declared encoding; do not call production identity helpers.
    raw_sha, text_sha = sha(raw(text)), sha(text.encode())
    snapshot = sha(json.dumps([SOURCE, raw_sha, text_sha, "feedparser-html/4"]).encode())
    document = sha(json.dumps([SOURCE, sha(KEY.encode()), snapshot, TITLE, None]).encode())
    return {"raw": raw_sha, "text": text_sha, "snapshot": snapshot, "document": document}


def test_independent_collectors_reconcile_contention_replay_and_changed_bytes(databases, tmp_path):
    _, reader, roles = databases
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute(
            "SELECT (SELECT count(*) FROM ow.sources),(SELECT count(*) FROM ow.snapshots),"
            "(SELECT count(*) FROM ow.documents),(SELECT count(*) FROM ow.jobs),"
            "(SELECT count(*) FROM ow.collection_runs)"
        ).fetchone() == (0, 0, 0, 0, 0)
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
    helper = Path(__file__).with_name("collector_process_fixture.py")
    raw_files = {}
    for version, text in [("A", TEXT_A), ("B", TEXT_B)]:
        path = tmp_path / (version + ".rss")
        path.write_bytes(raw(text))
        raw_files[version] = path
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PYTHONDONTWRITEBYTECODE": "1",
        "OW_COLLECTOR_DSN": roles["collector"],
        "OW_EVIDENCE_ROOT": str(store.root),
        "OW_INFERENCE_LOCK": str(tmp_path / "inference.lock"),
    }
    children, outcomes = [], []

    def launch(label, version, descriptors=()):
        observation = tmp_path / (label + ".json")
        command = [
            sys.executable,
            "-I",
            str(helper),
            str(config),
            str(raw_files[version]),
            str(observation),
        ]
        if descriptors:
            command += ["--entered", str(descriptors[0]), "--release", str(descriptors[1])]
        process = subprocess.Popen(
            command,
            cwd=tmp_path,
            env=env,
            pass_fds=descriptors,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        children.append(process)
        return process, observation, label, version

    def finish(child, status):
        process, observation, label, version = child
        stdout, stderr = process.communicate(timeout=15)
        assert process.returncode == 0 and stderr == b""
        rows = json.loads(stdout)
        assert len(rows) == 1 and rows[0]["source_id"] == SOURCE
        result = rows[0]
        assert result["status"] == status
        observed = json.loads(observation.read_text())
        assert observed["pid"] == process.pid
        assert observed["origin"] == osint_workbench.__file__
        assert observed["parser_origin"] == str(
            Path(osint_workbench.__file__).with_name("feed_parser.py")
        )
        assert observed["backend_calls"] == observed["requests"] == (status == "success")
        if status == "success":
            assert result["documents"] == 1
            assert result["document_ids"] == [
                expected(TEXT_A if version == "A" else TEXT_B)["document"]
            ]
            assert result["suppressed_documents"] == result["refused_documents"] == 0
        else:
            assert result == {"source_id": SOURCE, "status": "busy", "documents": 0}
        outcomes.append({"label": label, "version": version, "result": result, **observed})
        return result

    entered, sender = os.pipe()
    receiver, release = os.pipe()
    descriptors = {entered, sender, receiver, release}
    try:
        held = launch("A-held", "A", (sender, receiver))
        os.close(sender)
        descriptors.remove(sender)
        os.close(receiver)
        descriptors.remove(receiver)
        assert select.select([entered], [], [], 10)[0], "collector did not reach its transport"
        assert os.read(entered, 1) == b"r"
        # A separate native session proves this is real source-lock contention,
        # rather than merely two processes running at unrelated times.
        with psycopg.connect(roles["admin"]) as conn:
            assert not conn.execute(
                "SELECT pg_try_advisory_lock(hashtextextended(%s,418287406))", (SOURCE,)
            ).fetchone()[0]
            assert conn.execute(
                "SELECT status,accepted_documents FROM ow.collection_runs WHERE source_id=%s",
                (SOURCE,),
            ).fetchall() == [("running", 0)]
        finish(launch("A-busy", "A"), "busy")
        os.write(release, b"g")
        finish(held, "success")
        finish(launch("A-replay", "A"), "success")
        finish(launch("B-changed", "B"), "success")
        finish(launch("B-replay", "B"), "success")
    finally:
        # Release only this test's barrier and wait/reap every owned process,
        # including assertion-failure paths; never leave an admitted collector.
        try:
            os.write(release, b"g")
        except OSError:
            pass
        for descriptor in descriptors:
            os.close(descriptor)
        for process in children:
            if process.poll() is None:
                try:
                    process.communicate(timeout=12)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.communicate(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate(timeout=3)
        assert all(process.poll() is not None for process in children)
    assert len({row["pid"] for row in outcomes}) == 5
    counts = Counter({"accepted": 0, "busy": 0, "refused": 0})
    for row in outcomes:
        counts[{"success": "accepted", "busy": "busy"}.get(row["result"]["status"], "refused")] += 1
    assert counts == {"accepted": 4, "busy": 1, "refused": 0}
    versions = [expected(TEXT_A), expected(TEXT_B)]
    with psycopg.connect(roles["admin"]) as conn:
        assert conn.execute(
            "SELECT pg_try_advisory_lock(hashtextextended(%s,418287406))", (SOURCE,)
        ).fetchone() == (True,)
        assert conn.execute(
            "SELECT (SELECT count(*) FROM ow.sources),(SELECT count(*) FROM ow.snapshots),"
            "(SELECT count(*) FROM ow.documents),(SELECT count(*) FROM ow.document_heads),"
            "(SELECT count(*) FROM ow.jobs),(SELECT count(*) FROM ow.collection_runs)"
        ).fetchone() == (1, 2, 2, 1, 2, 4)
        assert conn.execute(
            "SELECT pg_advisory_unlock(hashtextextended(%s,418287406))", (SOURCE,)
        ).fetchone() == (True,)
        snapshots = conn.execute(
            "SELECT snapshot_id,raw_sha256,text_sha256,extractor FROM ow.snapshots "
            "WHERE source_id=%s ORDER BY snapshot_id",
            (SOURCE,),
        ).fetchall()
        assert snapshots == sorted(
            (v["snapshot"], v["raw"], v["text"], "feedparser-html/4") for v in versions
        )
        documents = conn.execute(
            "SELECT document_id,external_key,snapshot_id,title,body,published_at "
            "FROM ow.documents WHERE source_id=%s ORDER BY document_id",
            (SOURCE,),
        ).fetchall()
        assert documents == sorted(
            (v["document"], sha(KEY.encode()), v["snapshot"], TITLE, text, None)
            for v, text in zip(versions, [TEXT_A, TEXT_B], strict=True)
        )
        assert conn.execute(
            "SELECT external_key,document_id FROM ow.document_heads WHERE source_id=%s",
            (SOURCE,),
        ).fetchall() == [(sha(KEY.encode()), versions[1]["document"])]
        jobs = conn.execute(
            "SELECT kind,dedup_key,payload,status,attempt FROM ow.jobs WHERE dedup_key=ANY(%s) "
            "ORDER BY dedup_key",
            ([v["document"] for v in versions],),
        ).fetchall()
        assert jobs == sorted(
            (
                "document.accepted",
                v["document"],
                {"document_id": v["document"], "snapshot_id": v["snapshot"]},
                "ready",
                0,
            )
            for v in versions
        )
        runs = conn.execute(
            "SELECT run_id::text,status,error_code,accepted_documents,suppressed_documents,"
            "refused_documents,raw_sha256,http_status,finished_at IS NOT NULL "
            "FROM ow.collection_runs WHERE source_id=%s",
            (SOURCE,),
        ).fetchall()
        accepted = [row for row in outcomes if row["result"]["status"] == "success"]
        assert sorted(runs) == sorted(
            (
                row["result"]["run_id"],
                "succeeded",
                None,
                1,
                0,
                0,
                expected(TEXT_A if row["version"] == "A" else TEXT_B)["raw"],
                200,
                True,
            )
            for row in accepted
        )
    objects = {v["raw"]: raw(t) for v, t in zip(versions, [TEXT_A, TEXT_B], strict=True)}
    objects.update({v["text"]: t.encode() for v, t in zip(versions, [TEXT_A, TEXT_B], strict=True)})
    for digest, content in objects.items():
        actual = (store.root / digest[:2] / digest).read_bytes()
        assert actual == content and sha(actual) == digest
    stored = {path.name for path in store.root.glob("??/*") if path.is_file()}
    assert stored == set(objects)
    service = ReadService(reader, EvidenceStore(store.root, read_only=True))
    for version, text in zip(versions, [TEXT_A, TEXT_B], strict=True):
        document = service.document(version["document"])
        assert document["text"] == text and document["snapshot_id"] == version["snapshot"]
        assert document["integrity"] == "verified"
    assert service.search("original")["results"] == []
    assert [row["document_id"] for row in service.search("revised")["results"]] == [
        versions[1]["document"]
    ]
    assert not (tmp_path / "inference.lock.unknown").exists()
    receipt = {
        "profile": "single-item-rss-collector-process-replay-v1",
        "children": outcomes,
        "outcomes": dict(counts),
        "snapshots": 2,
        "documents": 2,
        "heads": 1,
        "jobs": 2,
        "successful_runs": 4,
        "cas_objects": len(objects),
        "versions": versions,
        "source_lock_available_after_exit": True,
        "all_children_exited_cleanly": True,
        "transport": "authored HTTP stream; no network/provider qualification",
        "fixture_sha256": {
            helper.name: sha(helper.read_bytes()),
            Path(__file__).name: sha(Path(__file__).read_bytes()),
        },
    }
    (tmp_path / "replay-receipt.json").write_text(json.dumps(receipt, indent=2))

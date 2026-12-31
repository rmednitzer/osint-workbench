"""Child-local timing faults around real collector commits and index encoding."""

import argparse
import ast
import hashlib
import importlib.util
import inspect
import json
import os
import select
import sys
from pathlib import Path

import psycopg

from osint_workbench import cli, collection, evidence, local_encoder, vector_index

# The hooks below depend on the ordering of filesystem and SQL effects inside
# these functions. Review those boundaries against the installed package and
# the locked driver before renewing a digest. A new line number alone cannot
# establish that the same operation has committed.
BOUND_SOURCE = {
    "collection": "16e4abca724510e4721bc9f9e43445909a1e4cf3f89a16206e2226d84d668219",
    "evidence": "86e4d1d432274115d5087c1c9743e7faf2d0edc7bad12452b4b316494cd44076",
    "vector_index": "0bcb78680c8eda89c0e65cd561466b5bd8d9a9b47f933156df38bd8f343fb834",
    "local_encoder": "c31adfb38d46be29dfe211db6b10c14657e4dd98ba874f4f4a3e244cb2657c62",
}
PSYCOPG_SOURCE = "003bdde91851dccb283e2464cffbf97e54d35948b34c191eb70d05c794ddfb9b"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def main():
    if not __debug__:
        raise RuntimeError("interruption tests require active boundary assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["collect", "index"])
    parser.add_argument("--fault", choices=["raw-link", "item-before", "item-ack", "final-after"])
    parser.add_argument("--config", type=Path)
    parser.add_argument("--raw", type=Path)
    parser.add_argument("--observation", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--items", type=Path)
    parser.add_argument("--admitted", type=int)
    parser.add_argument("--admit-release", type=int)
    parser.add_argument("--boundary", type=int, required=True)
    parser.add_argument("--boundary-release", type=int, required=True)
    args = parser.parse_args()
    for name in BOUND_SOURCE:
        module = globals()[name]
        assert sha(Path(module.__file__).read_bytes()) == BOUND_SOURCE[name]
    original_commit = psycopg.Connection.commit
    assert sha(Path(inspect.getsourcefile(original_commit)).read_bytes()) == PSYCOPG_SOURCE
    hits = 0

    def boundary(phase, *, wait=True, **facts):
        nonlocal hits
        hits += 1
        assert hits == 1, "unexpected second fault boundary"
        packet = json.dumps({"phase": phase, "pid": os.getpid(), **facts}).encode() + b"\n"
        assert len(packet) < 4096
        assert os.write(args.boundary, packet) == len(packet)
        if wait:
            # Permit the parent's real query encoder its own 45-second bound.
            # This is a test rendezvous, not a change to native admission.
            timeout = 90 if phase == "index-second" else 45
            assert select.select([args.boundary_release], [], [], timeout)[0], (
                "fault barrier expired"
            )
            assert os.read(args.boundary_release, 1) == b"g"

    if args.mode == "collect":
        assert args.fault is not None
        assert all(value is not None for value in (args.config, args.raw, args.observation))
        # The parent starts this child in its private fixture directory.
        # Check the collector's setting against an independent, fixed location.
        root = Path.cwd() / "objects"
        if (
            os.environ.get("OW_EVIDENCE_ROOT") != str(root)
            or root.is_symlink()
            or not root.is_dir()
        ):
            raise RuntimeError("unexpected collector fixture root")
        body = args.raw.read_bytes()
        target_sha = sha(body)
        source_id = json.loads(args.config.read_text())["sources"][0]["source_id"]
        parsed = ast.parse(Path(collection.__file__).read_text())
        collect = next(
            n for n in parsed.body if isinstance(n, ast.FunctionDef) and n.name == "collect"
        )

        def commit_line(marker):
            candidates = []
            for block in ast.walk(collect):
                statements = getattr(block, "body", None)
                if not isinstance(statements, list):
                    continue
                for before, call in zip(statements, statements[1:], strict=False):
                    if not (
                        isinstance(call, ast.Expr)
                        and isinstance(call.value, ast.Call)
                        and isinstance(call.value.func, ast.Attribute)
                        and isinstance(call.value.func.value, ast.Name)
                        and call.value.func.value.id == "conn"
                        and call.value.func.attr == "commit"
                    ):
                        continue
                    if any(
                        isinstance(n, ast.Constant)
                        and isinstance(n.value, str)
                        and marker in n.value
                        for n in ast.walk(before)
                    ):
                        candidates.append(call.lineno)
            assert len(candidates) == 1
            return candidates[0]

        item_line = commit_line("accepted_documents=accepted_documents+1")
        final_line = commit_line("UPDATE ow.sources SET last_success=clock_timestamp()")

        def transaction_fault(conn):
            caller = sys._getframe(1)
            matching = (
                caller.f_code is collection.collect.__code__
                and caller.f_locals.get("conn") is conn
                and caller.f_locals["source"].source_id == source_id
            )
            target = item_line if args.fault in ("item-before", "item-ack") else final_line
            if not matching or caller.f_lineno != target or args.fault == "raw-link":
                return original_commit(conn)
            assert hits == 0, "unexpected repeated matching commit before any effect"
            facts = {
                "run_id": str(caller.f_locals["run_id"]),
                "backend_pid": conn.info.backend_pid,
            }
            if args.fault == "item-before":
                boundary(args.fault, **facts)
                return original_commit(conn)
            value = original_commit(conn)  # Actual native commit, exactly once.
            if args.fault == "item-ack":
                boundary(args.fault, wait=False, **facts)
                raise psycopg.OperationalError("SYNTHETIC_COMMIT_ACK_LOST")
            assert args.fault == "final-after"
            boundary(args.fault, **facts)
            return value

        original_link = os.link

        def link_fault(src, dst, **kwargs):
            caller = sys._getframe(1)
            if not (
                args.fault == "raw-link"
                and caller.f_code is evidence.EvidenceStore._put_admitted.__code__
                and dst == target_sha
            ):
                return original_link(src, dst, **kwargs)
            directory = kwargs["src_dir_fd"]
            assert kwargs == {
                "src_dir_fd": directory,
                "dst_dir_fd": directory,
                "follow_symlinks": False,
            }
            assert caller.f_locals["data"] == body and caller.f_locals["sha"] == target_sha
            path = root / target_sha[:2]
            info = os.fstat(directory)
            assert (info.st_dev, info.st_ino) == (
                path.stat().st_dev,
                path.stat().st_ino,
            )
            assert Path(os.readlink(f"/proc/self/fd/{directory}")) == path
            staged = os.stat(src, dir_fd=directory, follow_symlinks=False)
            assert staged.st_nlink == 1 and staged.st_size == len(body)
            boundary(
                "raw-link",
                staging=src,
                device=info.st_dev,
                directory_inode=info.st_ino,
                staging_inode=staged.st_ino,
            )
            return original_link(src, dst, **kwargs)

        psycopg.Connection.commit = transaction_fault
        os.link = link_fault
        helper = Path(__file__).with_name("collector_process_fixture.py")
        spec = importlib.util.spec_from_file_location("bound_collector_fixture", helper)
        existing = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(existing)
        sys.argv = [str(helper), str(args.config), str(args.raw), str(args.observation)]
        if args.admitted is not None:
            assert args.admit_release is not None
            sys.argv += [
                "--entered",
                str(args.admitted),
                "--release",
                str(args.admit_release),
            ]
        try:
            existing.main()
        finally:
            os.link = original_link
            psycopg.Connection.commit = original_commit
    else:
        assert args.fault is None and args.manifest is not None and args.items is not None
        items = json.loads(args.items.read_text())
        assert len(items) == 2 and items == sorted(items, key=lambda row: row["document_id"])
        original_chunks = local_encoder.LocalEncoder.chunks
        completed = []

        def timed_chunks(encoder, text):
            caller = sys._getframe(1)
            assert caller.f_code is vector_index.VectorIndex.build.__code__
            position = len(completed)
            assert position in (0, 1)
            expected = items[position]
            assert caller.f_locals["row"]["document_id"] == expected["document_id"]
            assert text == expected["text"]
            if position == 1:
                boundary(
                    "index-second",
                    generation_id=str(caller.f_locals["generation"]),
                    backend_pid=caller.f_locals["authority"].info.backend_pid,
                )
            value = original_chunks(encoder, text)
            assert value and all(
                any(component != 0 for component in row["vector"]) for row in value
            )
            completed.append(expected["document_id"])
            return value

        local_encoder.LocalEncoder.chunks = timed_chunks
        sys.argv = [
            "osint-workbench",
            "index",
            "build",
            "--manifest",
            str(args.manifest),
        ]
        try:
            cli.main()
        finally:
            local_encoder.LocalEncoder.chunks = original_chunks


if __name__ == "__main__":
    main()

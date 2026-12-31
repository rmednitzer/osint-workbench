import argparse
import asyncio
import json
import os
import stat
import sys
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from . import (
    cloud,
    collection_history,
    diagnostics,
    evaluation,
    garbage_collection,
    health,
    intelligence,
    kev_projection,
    lifecycle,
    observations,
    quality,
    record_purge,
    recovery,
)
from .advisory import UtcDatetime
from .api_acquisition import ApiSource, collect_api
from .collection import collect, collect_due
from .contracts import DocumentInput, SourceConfig
from .database import SCHEMA_VERSION, Database, migrate
from .errors import WorkbenchError
from .evidence import DEFAULT_MAX_BYTES, EvidenceStore
from .jobs import Jobs
from .local_api import LocalApiGenerator, LocalApiManifest
from .local_encoder import EncoderManifest, LocalEncoder
from .local_generation import GeneratorManifest, LocalGenerator
from .local_reranker import LocalReranker, RerankerManifest
from .retrieval_profile import VERSION as RETRIEVAL_VERSION
from .service import ReadService
from .vector_index import VectorIndex, migrate_retrieval
from .worker import enqueue_chunk, run_batch, run_once


def _dsn(name):
    value = os.environ.get(name)
    if not value:
        raise WorkbenchError("DATABASE_CONFIGURATION_REQUIRED")
    return value


def _writable_store():
    group = os.environ.get("OW_EVIDENCE_READ_GID")
    if group is not None and (not group.isascii() or not group.isdecimal()):
        raise WorkbenchError("INVALID_EVIDENCE_GROUP")
    gid = int(group) if group is not None else None
    if gid is not None and not 0 <= gid < 2**32 - 1:
        raise WorkbenchError("INVALID_EVIDENCE_GROUP")
    return EvidenceStore(
        Path(os.environ["OW_EVIDENCE_ROOT"]), shared_group=gid, max_bytes=_evidence_budget()
    )


def _evidence_budget():
    budget = os.environ.get("OW_EVIDENCE_MAX_BYTES")
    if budget is not None and (not budget.isascii() or not budget.isdecimal()):
        raise WorkbenchError("INVALID_EVIDENCE_BUDGET")
    return int(budget) if budget is not None else DEFAULT_MAX_BYTES


def _manifest(path, model, *, profile="model"):
    data = _operator_bytes(path, profile=profile)
    try:
        return model.model_validate_json(data)
    except (ValidationError, ValueError):
        code = "API_CONFIGURATION_INVALID" if profile == "api" else "INVALID_CONFIGURATION_OR_INPUT"
        raise WorkbenchError(code) from None


def _operator_bytes(path, *, profile="model"):
    # Fixed call-site profiles, never selectors supplied by source/MCP/model text.
    maximum, invalid, oversized, unavailable = {
        "model": (
            65536,
            "MODEL_CONFIGURATION_INVALID",
            "MODEL_CONFIGURATION_TOO_LARGE",
            "MODEL_CONFIGURATION_UNAVAILABLE",
        ),
        "api": (
            65536,
            "API_CONFIGURATION_INVALID",
            "API_CONFIGURATION_TOO_LARGE",
            "API_CONFIGURATION_UNAVAILABLE",
        ),
        "cloud": (
            65536,
            "CLOUD_POLICY_INVALID",
            "CLOUD_POLICY_TOO_LARGE",
            "CLOUD_POLICY_UNAVAILABLE",
        ),
        "sources": (
            8 * 1024 * 1024,
            "INVALID_CONFIGURATION_OR_INPUT",
            "SOURCE_CONFIGURATION_TOO_LARGE",
            "INVALID_CONFIGURATION_OR_INPUT",
        ),
        "observation": (
            observations.MAX_BYTES,
            "INVALID_DOMAIN_SNAPSHOT",
            "INVALID_DOMAIN_SNAPSHOT",
            "INVALID_DOMAIN_SNAPSHOT",
        ),
        "text": (
            4_000_000,  # At most four UTF-8 bytes per permitted Unicode code point.
            "INVALID_CONFIGURATION_OR_INPUT",
            "IMPORT_INPUT_TOO_LARGE",
            "INVALID_CONFIGURATION_OR_INPUT",
        ),
    }[profile]
    # The operator selects paths; MCP/source/model text does not.
    # Refuse final symlinks, devices and FIFOs before reading, avoiding special-file
    # waits before inference deadlines apply. Regular-file I/O has no application deadline.
    fd = None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise WorkbenchError(invalid)
        if info.st_size > maximum:
            raise WorkbenchError(oversized)
        with os.fdopen(fd, "rb") as stream:
            fd = None  # The stream owns the descriptor after successful wrapping.
            data = stream.read(maximum + 1)
    except OSError:
        raise WorkbenchError(unavailable) from None
    finally:
        if fd is not None:
            os.close(fd)
    if len(data) > maximum:
        raise WorkbenchError(oversized)
    return data


def _generator(args, db=None):
    # Explicit native, local API or governed cloud selection; no fallback.
    api_manifest = getattr(args, "local_api_manifest", None)
    if sum(value is not None for value in (args.manifest, api_manifest, args.route)) != 1:
        raise WorkbenchError("GENERATOR_SELECTION_REQUIRED")
    if api_manifest is not None:
        if args.cloud_policy is not None:
            raise WorkbenchError("GENERATOR_SELECTION_REQUIRED")
        return LocalApiGenerator(_manifest(api_manifest, LocalApiManifest))
    if args.manifest is not None:
        return LocalGenerator(_manifest(args.manifest, GeneratorManifest))
    if args.cloud_policy is None or db is None:
        raise WorkbenchError("CLOUD_POLICY_REQUIRED")
    policy, policy_sha = cloud.load_policy(_operator_bytes(args.cloud_policy, profile="cloud"))
    return cloud.GovernedGenerator(db, policy, policy_sha, args.route)


def _encoder(path):
    return LocalEncoder(_manifest(path, EncoderManifest))


def _read_service():
    return ReadService(
        Database(_dsn("OW_READER_DSN")),
        EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True),
        encoder=_encoder(os.environ["OW_ENCODER_MANIFEST"])
        if os.environ.get("OW_ENCODER_MANIFEST")
        else None,
        reranker=LocalReranker(_manifest(os.environ["OW_RERANKER_MANIFEST"], RerankerManifest))
        if os.environ.get("OW_RERANKER_MANIFEST")
        else None,
    )


def _evaluation_input(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > evaluation.MAX_INPUT_BYTES:
            raise WorkbenchError("EVALUATION_INPUT_INVALID")
        data = stream.read(evaluation.MAX_INPUT_BYTES + 1)
    if len(data) > evaluation.MAX_INPUT_BYTES:
        raise WorkbenchError("EVALUATION_INPUT_INVALID")
    return data


def main():
    parser = argparse.ArgumentParser(prog="osint-workbench")
    sub = parser.add_subparsers(dest="command", required=True)
    diagnostic = sub.add_parser(
        "diagnose", help="Report local capabilities and optional reader checks"
    )
    diagnostic.add_argument("--check-reader", action="store_true")
    diagnostic.add_argument("--check-capacity", action="store_true")
    assess = sub.add_parser("evaluate", help="Measure rankings against a labelled evaluation suite")
    modes = assess.add_subparsers(dest="mode", required=True)
    replay = modes.add_parser("replay", help="Score saved predictions against a labelled suite")
    replay.add_argument("--suite", type=Path, required=True)
    replay.add_argument("--predictions", type=Path, required=True)
    replay.add_argument("--file", type=Path, required=True)
    comparison = modes.add_parser(
        "compare", help="Compare baseline and candidate rankings on one suite"
    )
    comparison.add_argument("--suite", type=Path, required=True)
    comparison.add_argument("--baseline", type=Path, required=True)
    comparison.add_argument("--candidate", type=Path, required=True)
    comparison.add_argument("--file", type=Path, required=True)
    comparison.add_argument(
        "--statistics", action="store_true", help="Report bounded query-level statistics"
    )
    local = modes.add_parser("local", help="Measure configured local retrieval on a labelled suite")
    local.add_argument("--suite", type=Path, required=True)
    local.add_argument("--output", type=Path, required=True)
    local.add_argument("--encoder-manifest", type=Path)
    local.add_argument("--reranker-manifest", type=Path)
    local.add_argument("--budget-seconds", type=float, default=120)
    local.add_argument("--source-revision")
    sub.add_parser("migrate", help="Apply pending core database migrations")
    sub.add_parser("migrate-retrieval", help="Apply the optional retrieval schema migrations")
    backup = sub.add_parser("checkpoint", help="Measure capacity or capture a private checkpoint")
    target = backup.add_mutually_exclusive_group(required=True)
    target.add_argument("--file", type=Path)
    target.add_argument(
        "--measure", action="store_true", help="Report usage of each ceiling and write nothing"
    )
    recovered = sub.add_parser("restore", help="Restore a verified checkpoint into an empty target")
    recovered.add_argument("--file", type=Path, required=True)
    recovered.add_argument("--sha256", required=True)
    recovered.add_argument("--policy-file", type=Path, required=True)
    recovered.add_argument("--policy-sha256", required=True)
    recovered.add_argument("--minimum-policy-revision", type=int, required=True)
    purge = sub.add_parser("purge", help="Plan, apply or inspect a reviewed record purge")
    purge.add_argument("action", choices=["plan", "apply", "receipt"])
    purge.add_argument("--file", type=Path, required=True)
    purge.add_argument("--document-id")
    purge.add_argument("--operation-id")
    purge.add_argument("--actor")
    purge.add_argument("--rationale")
    purge.add_argument("--sha256")
    runs = sub.add_parser("runs", help="Prune old collection runs after a preview")
    runs.add_argument("action", choices=["plan", "apply"])
    runs.add_argument("--older-than-days", type=int)
    runs.add_argument("--cutoff")
    runs.add_argument("--after")
    runs.add_argument("--sha256")
    gc = sub.add_parser("gc", help="Plan or apply cleanup of unreferenced evidence objects")
    gc.add_argument("action", choices=["plan", "apply"])
    gc.add_argument("--file", type=Path, required=True)
    gc.add_argument("--operation-id")
    gc.add_argument("--minimum-age-seconds", type=int, default=86400)
    gc.add_argument("--batch", action="store_true", help="plan one bounded batch of orphans")
    gc.add_argument(
        "--after-plan", type=Path, help="continue a batch sequence with its prior plan and --sha256"
    )
    gc.add_argument("--sha256")
    gc.add_argument("--journal", type=Path)
    staging = sub.add_parser("staging", help="Clear staging files that killed writers left")
    staging.add_argument("action", choices=["quarantine"])
    staging.add_argument("--journal", type=Path, required=True)
    life = sub.add_parser(
        "lifecycle", help="Inspect or manage record retention and preservation holds"
    )
    life.add_argument(
        "action", choices=["inspect", "retention", "hold", "release", "retire", "export-policy"]
    )
    life.add_argument("--document-id")
    life.add_argument("--operation-id")
    life.add_argument("--actor")
    life.add_argument("--rationale")
    life.add_argument("--retention-class")
    life.add_argument("--retain-until")
    life.add_argument("--hold-id")
    life.add_argument("--file", type=Path)
    enrich = sub.add_parser("enrich", help="Enqueue, run or reconcile configured extraction jobs")
    enrich.add_argument("action", choices=["enqueue", "work-once", "work", "reconcile"])
    enrich.add_argument("--max-jobs", type=int)
    enrich.add_argument("--manifest", type=Path)
    enrich.add_argument("--local-api-manifest", type=Path)
    enrich.add_argument("--confirm-terminated", action="store_true")
    enrich.add_argument("--termination-evidence-sha256")
    enrich.add_argument("--request-operation-id")
    enrich.add_argument("--route")
    enrich.add_argument("--cloud-policy", type=Path)
    enrich.add_argument("--data-class", choices=["public", "internal", "personal", "special"])
    enrich.add_argument("--document-id")
    enrich.add_argument("--operation-id", default="initial")
    exposure = sub.add_parser(
        "cloud-exposure", help="Report policy caps and cloud exposure by route and currency"
    )
    exposure.add_argument("--cloud-policy", type=Path, required=True)
    ledger = sub.add_parser(
        "cloud-ledger", help="Inspect unsettled attempts or record a reviewed settlement"
    )
    ledger.add_argument("action", choices=["unsettled", "settle"])
    ledger.add_argument("--route")
    ledger.add_argument("--include-estimated", action="store_true")
    ledger.add_argument("--attempt-id")
    ledger.add_argument(
        "--basis", choices=["invoice", "usage_export", "provider_statement", "not_dispatched"]
    )
    ledger.add_argument("--cost")
    ledger.add_argument("--currency")
    ledger.add_argument("--evidence", type=Path)
    ledger.add_argument("--actor")
    ledger.add_argument("--rationale")
    rev = sub.add_parser("review", help="Accept or reject one assertion with reviewer authority")
    rev.add_argument("assertion_id")
    rev.add_argument("--decision", choices=["accept", "reject"], required=True)
    rev.add_argument("--actor", required=True)
    rev.add_argument("--rationale", required=True)
    brief = sub.add_parser(
        "briefing", help="Create or read a cited briefing from accepted assertions"
    )
    brief.add_argument("action", choices=["create", "show"])
    brief.add_argument("--document-id", action="append")
    brief.add_argument("--briefing-id")
    index_parser = sub.add_parser(
        "index", help="Build or activate a configured retrieval generation"
    )
    index_parser.add_argument("action", choices=["build", "activate"])
    index_parser.add_argument("--manifest", type=Path, required=True)
    index_parser.add_argument("--generation")
    imp = sub.add_parser("import-text", help="Import a local text file with its preserved evidence")
    imp.add_argument("--file", type=Path, required=True)
    imp.add_argument("--source-id", required=True)
    imp.add_argument("--title", required=True)
    imp.add_argument(
        "--published-at", help="Known source publication instant with UTC offset, otherwise omit"
    )
    scan = sub.add_parser("collect", help="Run one bounded feed or static HTML collection tick")
    scan.add_argument("--config", type=Path, required=True)
    scan.add_argument("--due-only", action="store_true")
    scan.add_argument("--max-sources", type=int)
    api_scan = sub.add_parser("collect-api", help="Run one due-aware page of a configured JSON API")
    api_scan.add_argument("--config", type=Path, required=True)
    api_scan.add_argument("--max-pages", type=int, default=1)
    api_scan.add_argument("--timeout-seconds", type=float, default=60)
    api_scan.add_argument("--restart", action="store_true")
    sub.add_parser("status", help="Read aggregate corpus, job and schema status")
    probe = sub.add_parser(
        "health", help="Check configured freshness, queue and retrieval thresholds"
    )
    probe.add_argument("--max-source-age-seconds", type=int, required=True)
    probe.add_argument("--max-pending-jobs", type=int, required=True)
    probe.add_argument("--max-failed-jobs", type=int, required=True)
    probe.add_argument("--require-retrieval", action="store_true")
    probe.add_argument(
        "--require-current-index",
        action="store_true",
        help="Require a compatible generation matching the current document heads",
    )
    probe.add_argument(
        "--profile-states",
        action="store_true",
        help="Report acquisition, jobs and retrieval states with coverage counts (format 2)",
    )
    probe.add_argument(
        "--require-complete-index",
        action="store_true",
        help="Require a current nonempty index with a vector for every head (format 2)",
    )
    search = sub.add_parser("search", help="Search current documents within optional filters")
    search.add_argument("query")
    search.add_argument("--source-id", help="Exact, case-sensitive source identifier")
    search.add_argument("--published-since", help="Inclusive publication instant with UTC offset")
    search.add_argument("--published-until", help="Exclusive publication instant with UTC offset")
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--offset", type=int, default=0)
    search.add_argument(
        "--view",
        choices=("excerpts", "references"),
        default="excerpts",
        help="Use references for ordered document and snapshot IDs without text",
    )
    observation = sub.add_parser("observation", help="Record and review offline domain snapshots")
    actions = observation.add_subparsers(dest="action", required=True)
    record = actions.add_parser("record", help="Record an offline domain snapshot for later review")
    record.add_argument("--file", type=Path, required=True)
    record.add_argument("--after", required=True, help="Last observed operation UUID or first")
    accept = actions.add_parser("accept", help="Accept a recorded snapshot with reviewer authority")
    accept.add_argument("--receipt-sha256", required=True)
    accept.add_argument("--confirm-removals", action="store_true")
    history = actions.add_parser(
        "history", help="Read domain snapshot history for one source and target"
    )
    history.add_argument("--limit", type=int, default=20)
    history.add_argument("--before", type=int)
    for action in (record, accept, history):
        action.add_argument("--source-id", required=True)
        action.add_argument("--target-id", required=True)
    for action in (record, accept):
        action.add_argument("--operation-id", required=True, help="Observation UUID")
        action.add_argument("--canary", required=True, help="Independently expected source marker")
    advisory = sub.add_parser(
        "advisory", help="Read a KEV advisory projection with verified evidence spans"
    )
    advisory.add_argument("document_id")
    advisory.add_argument("--publisher-id", required=True)
    sub.add_parser("mcp", help="Serve the seven bounded read-only tools over stdio")
    sub.add_parser("work-once", help="Claim and run one eligible document chunking job")
    chunk = sub.add_parser("chunk", help="Enqueue a new chunking operation for one document")
    chunk.add_argument("action", choices=["enqueue"])
    chunk.add_argument("--document-id", required=True)
    chunk.add_argument("--operation-id", required=True)
    batch = sub.add_parser("work", help="Run a bounded batch of eligible document chunking jobs")
    batch.add_argument("--max-jobs", type=int, default=32)
    job = sub.add_parser("job", help="Inspect, cancel, acknowledge or requeue recorded jobs")
    job.add_argument("action", choices=["inspect", "cancel", "list", "acknowledge", "requeue"])
    job.add_argument("job_id", nargs="?")
    job.add_argument("--attempt", type=int, help="Attempt of the failure, as job list shows it")
    job.add_argument("--actor")
    job.add_argument("--rationale")
    job.add_argument("--kind")
    job.add_argument("--error-code")
    job.add_argument("--include-acknowledged", action="store_true")
    job.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    try:
        if args.command == "diagnose":
            value = diagnostics.diagnose(
                check_reader=args.check_reader, check_capacity=args.check_capacity
            )
            print(json.dumps(value))
            asked = args.check_reader or args.check_capacity
            if asked and value["reader"]["state"] != "compatible":
                raise SystemExit(1)
            return
        if args.command == "evaluate":
            if args.mode == "compare":
                value = evaluation.compare(
                    _evaluation_input(args.suite),
                    _evaluation_input(args.baseline),
                    _evaluation_input(args.candidate),
                    statistics=args.statistics,
                )
                recovery._write_new(args.file, evaluation._canonical(value))
                print(
                    json.dumps(
                        {"sha256": value["sha256"], "semantic_acceptance": "not_established"}
                    )
                )
                return
            suite = evaluation.parse_suite(_evaluation_input(args.suite))
            if args.mode == "replay":
                predictions = evaluation.parse_predictions(_evaluation_input(args.predictions))
                value = evaluation.evaluate(suite, predictions)
                recovery._write_new(args.file, evaluation._canonical(value))
                passed = all(s["all_targets_met"] for s in value["payload"]["splits"].values())
                print(
                    json.dumps(
                        {
                            "sha256": value["sha256"],
                            "all_targets_met": passed,
                            "semantic_acceptance": "not_established",
                        }
                    )
                )
                if not passed:
                    raise SystemExit(2)
                return
            value = quality.run(
                suite,
                args.output,
                encoder=_encoder(args.encoder_manifest) if args.encoder_manifest else None,
                reranker=LocalReranker(_manifest(args.reranker_manifest, RerankerManifest))
                if args.reranker_manifest
                else None,
                budget_seconds=args.budget_seconds,
                source_revision=args.source_revision,
            )
            print(json.dumps(value, ensure_ascii=False))
            if value["status"] != "completed":
                raise SystemExit(1)
            if not value["all_targets_met"]:
                raise SystemExit(2)
            return
        elif args.command == "observation":
            if args.action == "record":
                value = observations.record(
                    Database(_dsn("OW_WRITER_DSN")),
                    _writable_store(),
                    _operator_bytes(args.file, profile="observation"),
                    source_id=args.source_id,
                    target_id=args.target_id,
                    operation_id=args.operation_id,
                    after=args.after,
                    canary=args.canary,
                )
            elif args.action == "accept":
                value = observations.accept(
                    Database(_dsn("OW_REVIEWER_DSN")),
                    EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True),
                    args.operation_id,
                    args.receipt_sha256,
                    source_id=args.source_id,
                    target_id=args.target_id,
                    canary=args.canary,
                    confirm_removals=args.confirm_removals,
                )
            else:
                value = observations.history(
                    Database(_dsn("OW_REVIEWER_DSN")),
                    args.source_id,
                    args.target_id,
                    before=args.before,
                    limit=args.limit,
                )
        elif args.command == "advisory":
            value = kev_projection.project(
                Database(_dsn("OW_READER_DSN")),
                EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True),
                args.document_id,
                args.publisher_id,
            )
        elif args.command == "purge":
            db = Database(_dsn("OW_PURGE_DSN"))
            if args.action == "plan":
                value = record_purge.plan(
                    db,
                    args.file,
                    document_id=args.document_id,
                    operation_id=args.operation_id,
                    actor=args.actor,
                    rationale=args.rationale,
                )
            elif args.sha256 is None:
                raise WorkbenchError("PURGE_PLAN_DIGEST_REQUIRED")
            elif args.action == "apply":
                value = record_purge.apply(db, args.file, args.sha256)
            else:
                if any(
                    arg is not None
                    for arg in (args.document_id, args.operation_id, args.actor, args.rationale)
                ):
                    raise WorkbenchError("INVALID_PURGE_REQUEST")
                value = record_purge.receipt(db, args.file, args.sha256)
        elif args.command == "runs":
            db = Database(_dsn("OW_PURGE_DSN"))
            if args.action == "plan":
                value = collection_history.plan(db, args.older_than_days, args.after)
            else:
                if args.sha256 is None:
                    raise WorkbenchError("RUN_PRUNE_DIGEST_REQUIRED")
                value = collection_history.apply(db, args.cutoff, args.sha256, args.after)
        elif args.command == "gc":
            db = Database(_dsn("OW_GC_DSN"))
            store = EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True)
            if args.action == "plan":
                value = garbage_collection.plan(
                    db,
                    store,
                    args.file,
                    operation_id=args.operation_id,
                    minimum_age_seconds=args.minimum_age_seconds,
                    batch=args.batch,
                    after_plan=args.after_plan,
                    previous_sha=args.sha256,
                )
            else:
                if args.batch or args.after_plan is not None:
                    raise WorkbenchError("GC_INVALID_CONTINUATION")
                if args.sha256 is None or args.journal is None:
                    raise WorkbenchError("GC_PLAN_DIGEST_AND_JOURNAL_REQUIRED")
                value = garbage_collection.apply(db, store, args.file, args.sha256, args.journal)
        elif args.command == "staging":
            value = garbage_collection.quarantine_staging(
                EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True), args.journal
            )
            print(json.dumps(value))
            if value["status"] != "completed":
                raise SystemExit(1)
            return
        elif args.command == "checkpoint":
            value = recovery.checkpoint(
                Database(_dsn("OW_RECOVERY_DSN")),
                EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True),
                args.file,
            )
        elif args.command == "restore":
            value = recovery.restore(
                Database(_dsn("OW_RECOVERY_DSN")),
                args.file,
                args.sha256,
                Path(os.environ["OW_EVIDENCE_ROOT"]),
                policy_path=args.policy_file,
                policy_sha=args.policy_sha256,
                minimum_revision=args.minimum_policy_revision,
                max_bytes=_evidence_budget(),
            )
        elif args.command == "lifecycle":
            db = Database(_dsn("OW_LIFECYCLE_DSN"))
            if args.action == "export-policy":
                if args.file is None:
                    raise WorkbenchError("POLICY_FILE_REQUIRED")
                value = lifecycle.export_policy(db, args.file)
            elif args.action == "inspect":
                value = lifecycle.inspect(db, args.document_id)
            else:
                change = lifecycle.Change.model_validate_json(
                    json.dumps(
                        {
                            "action": args.action,
                            "document_id": args.document_id,
                            "operation_id": args.operation_id,
                            "actor": args.actor,
                            "rationale": args.rationale,
                            "retention_class": args.retention_class,
                            "retain_until": args.retain_until,
                            "hold_id": args.hold_id,
                        }
                    )
                )
                value = lifecycle.apply(db, change)
        elif args.command == "migrate":
            migrate(_dsn("OW_MIGRATION_DSN"))
            value = {"schema_version": SCHEMA_VERSION}
        elif args.command == "migrate-retrieval":
            migrate_retrieval(_dsn("OW_MIGRATION_DSN"))
            value = {
                "schema_version": SCHEMA_VERSION,
                "retrieval_schema_version": RETRIEVAL_VERSION,
            }
        elif args.command == "enrich":
            if args.action == "work" and (
                args.local_api_manifest is None
                or args.manifest is not None
                or args.route is not None
            ):
                raise WorkbenchError("LOCAL_API_BATCH_REQUIRED")
            if args.max_jobs is not None and (
                args.action != "work" or not 1 <= args.max_jobs <= 32
            ):
                raise WorkbenchError("INVALID_WORK_LIMIT")
            route_db = (
                Database(_dsn("OW_WRITER_DSN" if args.action == "enqueue" else "OW_DISPATCH_DSN"))
                if args.route is not None
                and args.manifest is None
                and args.local_api_manifest is None
                else None
            )
            generator = _generator(args, route_db)
            resolution = (
                args.confirm_terminated
                or args.termination_evidence_sha256 is not None
                or args.request_operation_id is not None
            )
            if resolution and (args.action != "reconcile" or args.local_api_manifest is None):
                raise WorkbenchError("INVALID_LOCAL_API_RECONCILIATION")
            if args.action == "reconcile":
                if args.route is not None:
                    raise WorkbenchError("REMOTE_RECONCILE_UNSUPPORTED")
                value = (
                    generator.reconcile(
                        operation_id=args.request_operation_id,
                        evidence_sha256=args.termination_evidence_sha256,
                        confirmed=args.confirm_terminated,
                    )
                    if args.local_api_manifest is not None
                    else generator.reconcile()
                )
            else:
                db = route_db or Database(
                    _dsn("OW_WRITER_DSN" if args.action == "enqueue" else "OW_ENRICHMENT_DSN")
                )
                if args.action != "enqueue":
                    db.validate_worker(
                        "ow_dispatcher" if args.route is not None else "ow_local_enricher",
                        kind=intelligence._kind(generator),
                    )
                if args.action == "enqueue":
                    if not args.document_id:
                        raise WorkbenchError("DOCUMENT_ID_REQUIRED")
                    value = intelligence.enqueue(
                        db,
                        generator,
                        args.document_id,
                        args.operation_id,
                        args.data_class,
                        describe=True,
                    )
                elif args.action == "work":
                    value = intelligence.enrich_batch(
                        db,
                        EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True),
                        generator,
                        max_jobs=args.max_jobs if args.max_jobs is not None else 4,
                    )
                    print(json.dumps(value))
                    if value["failed"] or value["blocked"]:
                        raise SystemExit(1)
                    return
                else:
                    value = intelligence.enrich_once(
                        db,
                        EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True),
                        generator,
                    )
        elif args.command == "cloud-exposure":
            # Read-only aggregate: per route and currency, never summed across them.
            policy, policy_sha = cloud.load_policy(
                _operator_bytes(args.cloud_policy, profile="cloud")
            )
            db = Database(_dsn("OW_WRITER_DSN"))
            value = {
                "policy_sha256": policy_sha,
                "routes": [
                    {
                        "route_id": route.route_id,
                        "currency": route.pricebook.currency,
                        "cap": str(route.cap),
                        "exposure": str(
                            cloud.exposure(db, route.route_id, route.pricebook.currency)
                        ),
                    }
                    for route in policy.routes
                ],
            }
        elif args.command == "cloud-ledger":
            # Settlement authority is separate from the writer that spends.
            db = Database(_dsn("OW_ACCOUNTING_DSN"))
            if args.action == "unsettled":
                value = cloud.unsettled(
                    db, route_id=args.route, include_estimated=args.include_estimated
                )
            else:
                try:
                    settlement = cloud.Settlement.model_validate_json(
                        json.dumps(
                            {
                                "attempt_id": args.attempt_id,
                                "basis": args.basis,
                                "cost": args.cost,
                                "currency": args.currency,
                                "evidence_sha256": cloud.evidence_digest(args.evidence)
                                if args.evidence is not None
                                else None,
                                "actor": args.actor,
                                "rationale": args.rationale,
                            }
                        )
                    )
                except ValidationError:
                    raise WorkbenchError("INVALID_SETTLEMENT") from None
                value = cloud.settle(db, settlement)
        elif args.command == "review":
            value = intelligence.review(
                Database(_dsn("OW_REVIEWER_DSN")),
                args.assertion_id,
                args.decision,
                args.actor,
                args.rationale,
            )
        elif args.command == "briefing" and args.action == "create":
            value = intelligence.create_briefing(Database(_dsn("OW_WRITER_DSN")), args.document_id)
        elif args.command == "index":
            index = VectorIndex(Database(_dsn("OW_WRITER_DSN")), _encoder(args.manifest))
            if args.action == "activate":
                if args.generation is None:
                    raise WorkbenchError("GENERATION_REQUIRED")
                value = index.activate(args.generation)
            else:
                if args.generation is not None:
                    raise WorkbenchError("UNEXPECTED_GENERATION")
                value = index.build(
                    EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True)
                )
        elif args.command == "chunk":
            value = enqueue_chunk(
                Database(_dsn("OW_WRITER_DSN")), args.document_id, args.operation_id
            )
        elif args.command in {"work-once", "work"}:
            if args.command == "work" and not 1 <= args.max_jobs <= 1000:
                raise WorkbenchError("INVALID_WORK_LIMIT")
            db = Database(_dsn("OW_CHUNK_DSN"))
            db.validate_worker("ow_chunk_worker")
            store = EvidenceStore(Path(os.environ["OW_EVIDENCE_ROOT"]), read_only=True)
            if args.command == "work-once":
                value = run_once(db, store)
            else:
                value = run_batch(db, store, max_jobs=args.max_jobs)
                print(json.dumps(value))
                if value["failed"]:
                    raise SystemExit(1)
                return
        elif args.command == "job":
            jobs = Jobs(Database(_dsn("OW_WRITER_DSN")))
            if args.action == "list":
                if args.job_id is not None:
                    raise WorkbenchError("INVALID_JOB_IDENTITY")
                value = jobs.failed(
                    kind=args.kind,
                    code=args.error_code,
                    include_acknowledged=args.include_acknowledged,
                    limit=args.limit,
                )
            elif args.action == "acknowledge":
                value = jobs.acknowledge(args.job_id, args.attempt, args.actor, args.rationale)
            elif args.action == "requeue":
                value = jobs.requeue(args.job_id, args.attempt)
            else:
                value = getattr(jobs, args.action)(args.job_id)
        elif args.command == "import-text":
            published_at = None
            if args.published_at is not None:
                if len(args.published_at) > 32:
                    raise WorkbenchError("INVALID_CONFIGURATION_OR_INPUT")
                published_at = TypeAdapter(UtcDatetime).validate_json(
                    json.dumps(args.published_at), strict=True
                )
            raw = _operator_bytes(args.file, profile="text")
            document = DocumentInput(
                source_id=args.source_id,
                external_id=args.file.name,
                title=args.title,
                text=raw.decode("utf-8"),
                published_at=published_at,
            )
            store = _writable_store()
            value = Database(_dsn("OW_WRITER_DSN")).ingest(document, raw, store, describe=True)
        elif args.command == "collect-api":
            source = _manifest(args.config, ApiSource, profile="api")
            db = Database(_dsn("OW_COLLECTOR_DSN"))
            db.validate_collector()
            value = collect_api(
                source,
                db,
                _writable_store(),
                max_pages=args.max_pages,
                timeout=args.timeout_seconds,
                restart=args.restart,
            )
        elif args.command == "collect":
            if args.max_sources is not None:
                if not args.due_only:
                    raise WorkbenchError("MAX_SOURCES_REQUIRES_DUE_ONLY")
                if not 1 <= args.max_sources <= 128:
                    raise WorkbenchError("INVALID_COLLECTION_LIMIT")
            encoded = _operator_bytes(args.config, profile="sources")
            config = SourceConfig.model_validate_json(encoded)
            if not config.sources:
                value = {"status": "unconfigured", "sources": 0}
            else:
                db = Database(_dsn("OW_COLLECTOR_DSN"))
                db.validate_collector()
                store = _writable_store()
                if args.due_only:
                    value = collect_due(
                        config.sources,
                        db,
                        store,
                        limit=32 if args.max_sources is None else args.max_sources,
                    )
                    print(json.dumps(value, ensure_ascii=False))
                    if value["status"] == "failed":
                        raise SystemExit(1)
                    return
                value = []
                for source in config.sources:
                    try:
                        result = collect(source, db, store, due_only=args.due_only)
                        value.append({"source_id": source.source_id, **result})
                    except WorkbenchError as exc:
                        # A failed source must not prevent independent configured sources.
                        value.append(
                            {"source_id": source.source_id, "status": "failed", "error": exc.code}
                        )
                if any(row["status"] == "failed" for row in value):
                    print(json.dumps(value, ensure_ascii=False))
                    raise SystemExit(1)
        elif args.command == "health":
            try:
                service = _read_service()
            except Exception:
                if not (args.profile_states or args.require_complete_index):
                    raise
                # Format 2 covers reader startup failure with the same fixed
                # projection as a failed query. Never forward a backend error.
                service = None
            value = health.check(
                service,
                max_source_age_seconds=args.max_source_age_seconds,
                max_pending_jobs=args.max_pending_jobs,
                max_failed_jobs=args.max_failed_jobs,
                require_retrieval=args.require_retrieval,
                require_current_index=args.require_current_index,
                profile_states=args.profile_states,
                require_complete_index=args.require_complete_index,
            )
            print(json.dumps(value))
            if not value["ready"]:
                raise SystemExit(1)
            return
        else:
            service = _read_service()
            if args.command == "briefing":
                value = service.briefing(args.briefing_id)
                print(json.dumps(value, ensure_ascii=False))
                return
            if args.command == "mcp":
                from .mcp_server import serve

                asyncio.run(serve(service))
                return
            if args.command == "search":
                value = service.search(
                    args.query,
                    limit=args.limit,
                    offset=args.offset,
                    source_id=args.source_id,
                    published_since=args.published_since,
                    published_until=args.published_until,
                    view=args.view,
                )
            else:
                value = service.status()
        print(json.dumps(value, default=str, ensure_ascii=False))
    except WorkbenchError as exc:
        print(json.dumps({"error": exc.code}), file=sys.stderr)
        raise SystemExit(1) from None
    except (ValidationError, ValueError, KeyError, OSError):
        print(json.dumps({"error": "INVALID_CONFIGURATION_OR_INPUT"}), file=sys.stderr)
        raise SystemExit(1) from None
    except Exception:
        print(json.dumps({"error": "BACKEND_UNAVAILABLE"}), file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()

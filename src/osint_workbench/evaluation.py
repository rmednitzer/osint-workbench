"""Bounded, offline ranking replay. Scorer success is not semantic acceptance.

Recall@k counts positive judged documents recovered / all positive judgments.
MRR@k is reciprocal rank of the first positive hit (zero when absent).
nDCG@k uses gain 2**grade-1 and log2(rank+1), with ideal order over the
complete judged corpus. Macro means exclude unanswerable queries; those have a
separate explicit-abstention rate. Returning no hits without abstaining is failure.
"""

import hashlib
import json
import math
import random
import sys
import unicodedata
from collections.abc import Iterable
from typing import Annotated, Literal, TypedDict

from pydantic import ConfigDict, Field, ValidationError, model_validator

from .contracts import Digest, Identifier, StrictModel
from .errors import WorkbenchError

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_JUDGMENTS = 20_000
SCORER_VERSION = "ranking-replay-v1"
STATISTICS_POLICY = "paired-ranking-statistics-v1"
EXACT_SIGN_LIMIT = 12
RANDOMIZATION_DRAWS = 9999
RANDOMIZATION_SEED = 0
WILSON_Z = 1.959963984540054
Grade = Annotated[int, Field(ge=0, le=3)]
UnitInterval = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class FrozenModel(StrictModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class CorpusDocument(FrozenModel):
    document_id: Identifier
    text: str = Field(min_length=1, max_length=100_000, repr=False)


class Judgment(FrozenModel):
    document_id: Identifier
    grade: Grade


class Query(FrozenModel):
    query_id: Identifier
    split: Literal["development", "held_out"]
    leakage_group: Identifier
    text: str = Field(min_length=1, max_length=4096, repr=False)
    answerable: bool
    judgments: tuple[Judgment, ...] = Field(min_length=1, max_length=200)


class Targets(FrozenModel):
    recall_at_k: UnitInterval
    mrr_at_k: UnitInterval
    ndcg_at_k: UnitInterval
    unanswerable_abstention_rate: UnitInterval


class Suite(FrozenModel):
    format: Literal[1]
    suite_id: Identifier
    label_origin: Literal["synthetic", "independently_labelled"]
    label_protocol: str = Field(min_length=1, max_length=2000)
    cutoff: int = Field(ge=1, le=100)
    targets: Targets
    corpus: tuple[CorpusDocument, ...] = Field(min_length=1, max_length=200)
    queries: tuple[Query, ...] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def complete_judgments_and_disjoint_queries(self):
        document_ids = {d.document_id for d in self.corpus}
        if len(document_ids) != len(self.corpus):
            raise ValueError("duplicate corpus identifier")
        if len({q.query_id for q in self.queries}) != len(self.queries):
            raise ValueError("duplicate query identifier")
        if sum(len(q.judgments) for q in self.queries) > MAX_JUDGMENTS:
            raise ValueError("judgment budget exceeded")
        groups: dict[str, str] = {}
        texts: dict[str, str] = {}
        for query in self.queries:
            judged = {j.document_id for j in query.judgments}
            if judged != document_ids or len(judged) != len(query.judgments):
                raise ValueError("complete unique corpus judgments required")
            if query.answerable != any(j.grade > 0 for j in query.judgments):
                raise ValueError("answerability disagrees with judgments")
            normalized = " ".join(unicodedata.normalize("NFKC", query.text).casefold().split())
            if not normalized:
                raise ValueError("empty normalized query")
            for mapping, key in ((groups, query.leakage_group), (texts, normalized)):
                if key in mapping and mapping[key] != query.split:
                    raise ValueError("cross-split leakage")
                mapping[key] = query.split
        return self


class Ranking(FrozenModel):
    query_id: Identifier
    abstained: bool
    document_ids: tuple[Identifier, ...] = Field(max_length=100)

    @model_validator(mode="after")
    def unique_ranking(self):
        if len(set(self.document_ids)) != len(self.document_ids):
            raise ValueError("duplicate ranking identifier")
        if self.abstained and self.document_ids:
            raise ValueError("abstention cannot return documents")
        return self


class Predictions(FrozenModel):
    format: Literal[1]
    suite_sha256: Digest
    system_id: Identifier
    system_manifest_sha256: Digest
    rankings: tuple[Ranking, ...] = Field(min_length=1, max_length=500)


def _canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def digest(model: FrozenModel) -> str:
    """SHA256 of canonical validated JSON, independent of input whitespace/key order."""
    return hashlib.sha256(_canonical(model.model_dump(mode="json"))).hexdigest()


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _constant(_value):
    raise ValueError("nonfinite JSON number")


def _parse(data: bytes, model):
    if not isinstance(data, bytes) or len(data) > MAX_INPUT_BYTES:
        raise WorkbenchError("EVALUATION_INPUT_INVALID")
    try:
        value = json.loads(data, object_pairs_hook=_pairs, parse_constant=_constant)
        return model.model_validate_json(_canonical(value))
    except (ValueError, TypeError, RecursionError, ValidationError, UnicodeError):
        raise WorkbenchError("EVALUATION_INPUT_INVALID") from None


def parse_suite(data: bytes) -> Suite:
    return _parse(data, Suite)


def parse_predictions(data: bytes) -> Predictions:
    return _parse(data, Predictions)


def _mean(values):
    return math.fsum(values) / len(values) if values else None


def evaluate(suite: Suite, predictions: Predictions) -> dict:
    """Evaluate an exact, suite-bound replay; perform no IO or model execution.

    Manifest digests identify operator-supplied model/config provenance; this
    evaluator does not independently attest their contents or detect paraphrases.
    Targets are hashed with the suite, never inferred from observed rankings.
    """
    if predictions.suite_sha256 != digest(suite):
        raise WorkbenchError("EVALUATION_SUITE_MISMATCH")
    rankings = {r.query_id: r for r in predictions.rankings}
    if len(rankings) != len(predictions.rankings) or set(rankings) != {
        q.query_id for q in suite.queries
    }:
        raise WorkbenchError("EVALUATION_QUERY_MISMATCH")
    corpus_ids = {d.document_id for d in suite.corpus}
    results = []
    for query in suite.queries:
        ranking = rankings[query.query_id]
        if not set(ranking.document_ids) <= corpus_ids:
            raise WorkbenchError("EVALUATION_UNKNOWN_DOCUMENT")
        grades = {j.document_id: j.grade for j in query.judgments}
        hits = ranking.document_ids[: suite.cutoff]
        recall = mrr = ndcg = None
        if query.answerable:
            positives = sum(g > 0 for g in grades.values())
            recall = sum(grades[d] > 0 for d in hits) / positives
            mrr = next((1 / rank for rank, d in enumerate(hits, 1) if grades[d] > 0), 0.0)
            dcg = math.fsum(
                (2 ** grades[d] - 1) / math.log2(rank + 1) for rank, d in enumerate(hits, 1)
            )
            ideal = sorted(grades.values(), reverse=True)[: suite.cutoff]
            idcg = math.fsum(
                (2**grade - 1) / math.log2(rank + 1) for rank, grade in enumerate(ideal, 1)
            )
            ndcg = dcg / idcg
        results.append(
            {
                "query_id": query.query_id,
                "split": query.split,
                "answerable": query.answerable,
                "recall_at_k": recall,
                "mrr_at_k": mrr,
                "ndcg_at_k": ndcg,
                "correct_abstention": None if query.answerable else ranking.abstained,
            }
        )
    summaries = {}
    for split in ("development", "held_out"):
        rows = [r for r in results if r["split"] == split]
        answerable = [r for r in rows if r["answerable"]]
        unanswerable = [r for r in rows if not r["answerable"]]
        metrics = {
            name: _mean([r[name] for r in answerable])
            for name in ("recall_at_k", "mrr_at_k", "ndcg_at_k")
        }
        # On unanswerable queries the flag is boolean. fsum counts True as one.
        metrics["unanswerable_abstention_rate"] = _mean(
            [r["correct_abstention"] for r in unanswerable]
        )
        gates = {
            name: None if value is None else value >= getattr(suite.targets, name)
            for name, value in metrics.items()
        }
        summaries[split] = {
            "answerable_queries": len(answerable),
            "unanswerable_queries": len(unanswerable),
            "metrics": metrics,
            "gates": gates,
            "all_targets_met": all(v is True for v in gates.values()),
        }
    receipt = {
        "format": 1,
        "kind": "offline_ranking_evaluation",
        "scorer": SCORER_VERSION,
        "suite_sha256": digest(suite),
        "predictions_sha256": digest(predictions),
        "system_id": predictions.system_id,
        "system_manifest_sha256": predictions.system_manifest_sha256,
        "label_origin": suite.label_origin,
        "cutoff": suite.cutoff,
        "semantic_acceptance": "not_established_by_ranking_replay",
        "splits": summaries,
        "queries": results,
    }
    return {"payload": receipt, "sha256": hashlib.sha256(_canonical(receipt)).hexdigest()}


def _abstention_interval(rows):
    trials = len(rows)
    successes = sum(row["correct_abstention"] for row in rows)
    result = {"successes": successes, "trials": trials, "rate": None, "wilson_95": None}
    if trials:
        rate = successes / trials
        denominator = 1 + WILSON_Z**2 / trials
        centre = (rate + WILSON_Z**2 / (2 * trials)) / denominator
        margin = (
            WILSON_Z
            * math.sqrt(rate * (1 - rate) / trials + WILSON_Z**2 / (4 * trials**2))
            / denominator
        )
        result.update(
            rate=rate,
            wilson_95={
                "lower": 0.0 if successes == 0 else max(0.0, centre - margin),
                "upper": 1.0 if successes == trials else min(1.0, centre + margin),
            },
        )
    return result


def _paired_randomization(deltas):
    result = {
        "paired_queries": len(deltas),
        "nonzero_differences": sum(value != 0 for value in deltas),
        "mean_delta": _mean(deltas),
        "method": None,
        "draws": 0,
        "seed": None,
        "extreme_draws": 0,
        "p_value": None,
    }
    if not deltas:
        return result
    # Binary64 differences are exact integer ratios with power-of-two denominators.
    # Use their common integer scale so permutation ties need no rounding tolerance.
    ratios = [value.as_integer_ratio() for value in deltas if value != 0]
    denominator = max((value[1] for value in ratios), default=1)
    weights = [numerator * (denominator // divisor) for numerator, divisor in ratios]
    observed = abs(sum(weights))
    nonzero = len(weights)
    exact = nonzero <= EXACT_SIGN_LIMIT
    draws = 1 << nonzero if exact else RANDOMIZATION_DRAWS
    signs: Iterable[int]
    if exact:
        signs = range(draws)
    else:
        # Reproducible statistical sampling only; never used for security.
        rng = random.Random(RANDOMIZATION_SEED)  # noqa: S311
        signs = (rng.getrandbits(nonzero) for _ in range(draws))
    extreme = sum(
        abs(sum(value if bits & (1 << index) else -value for index, value in enumerate(weights)))
        >= observed
        for bits in signs
    )
    result.update(
        method="exact_sign_enumeration" if exact else "monte_carlo_sign_sampling_plus_one",
        draws=draws,
        seed=None if exact else RANDOMIZATION_SEED,
        extreme_draws=extreme,
        p_value=extreme / draws if exact else (extreme + 1) / (draws + 1),
    )
    return result


def _comparison_statistics(suite, rows):
    # Known shared units cannot silently be treated as independent observations.
    # Distinct declarations still do not establish actual independence/exchangeability.
    groups, texts = set(), set()
    for query in suite.queries:
        text = " ".join(unicodedata.normalize("NFKC", query.text).casefold().split())
        if query.leakage_group in groups or text in texts:
            raise WorkbenchError("EVALUATION_STATISTICS_UNITS_INVALID")
        groups.add(query.leakage_group)
        texts.add(text)
    splits = {}
    for split in ("development", "held_out"):
        ordered = sorted(
            (query for query in suite.queries if query.split == split),
            key=lambda query: query.query_id,
        )
        splits[split] = {
            "unanswerable_abstention": {
                side: _abstention_interval(
                    [rows[side][query.query_id] for query in ordered if not query.answerable]
                )
                for side in ("baseline", "candidate")
            },
            "ndcg_gain": _paired_randomization(
                [
                    rows["candidate"][query.query_id]["ndcg_at_k"]
                    - rows["baseline"][query.query_id]["ndcg_at_k"]
                    for query in ordered
                    if query.answerable
                ]
            ),
        }
    return {
        "format": 1,
        "policy": STATISTICS_POLICY,
        "unit": "query_id",
        "ordering": "query_id",
        "unit_validation": "distinct_declared_leakage_groups_and_nfkc_casefold_query_text",
        "independence_and_exchangeability": "not_verified",
        "language_and_label_custody": "not_verified",
        "wilson": {"confidence": 0.95, "z": WILSON_Z, "population": "unanswerable_queries"},
        "randomization": {
            "metric": "ndcg_at_k",
            "alternative": "two_sided",
            "statistic": "absolute_sum_of_exact_binary64_differences",
            "tie_rule": "at_least_observed",
            "exact_nonzero_limit": EXACT_SIGN_LIMIT,
            "monte_carlo_draws": RANDOMIZATION_DRAWS,
            "monte_carlo_seed": RANDOMIZATION_SEED,
            "sampler": "python_random.Random.getrandbits",
            "python_implementation": sys.implementation.name,
            "python_version": list(sys.version_info[:3]),
        },
        "splits": splits,
    }


class _MetricChange(TypedDict):
    baseline: float | bool | None
    candidate: float | bool | None
    delta: float | None


class _ComparedQuery(TypedDict):
    query_id: str
    split: str
    answerable: bool
    metrics: dict[str, _MetricChange]


def compare(
    suite_data: bytes, baseline_data: bytes, candidate_data: bytes, *, statistics: bool = False
) -> dict:
    """Describe paired changes from bounded serialized JSON; never adopt a model.

    Accept bytes only: do not serialize caller-owned constructed Python models.
    Pair by query identity, never prediction order. Default receipts remain descriptive.
    Opt-in statistics assume independent/exchangeable queries without proving them.
    """
    if type(statistics) is not bool:
        raise WorkbenchError("EVALUATION_STATISTICS_CONFIGURATION_INVALID")
    suite = parse_suite(suite_data)
    baseline = parse_predictions(baseline_data)
    candidate = parse_predictions(candidate_data)
    receipts = {"baseline": evaluate(suite, baseline), "candidate": evaluate(suite, candidate)}
    rows = {
        side: {row["query_id"]: row for row in receipt["payload"]["queries"]}
        for side, receipt in receipts.items()
    }
    metrics = ("recall_at_k", "mrr_at_k", "ndcg_at_k", "unanswerable_abstention_rate")
    queries: list[_ComparedQuery] = []
    for query in suite.queries:
        changes: dict[str, _MetricChange] = {}
        for metric in metrics:
            field = "correct_abstention" if metric == "unanswerable_abstention_rate" else metric
            before = rows["baseline"][query.query_id][field]
            after = rows["candidate"][query.query_id][field]
            changes[metric] = {
                "baseline": before,
                "candidate": after,
                "delta": None if before is None or after is None else float(after) - float(before),
            }
        queries.append(
            {
                "query_id": query.query_id,
                "split": query.split,
                "answerable": query.answerable,
                "metrics": changes,
            }
        )
    splits = {}
    for split in ("development", "held_out"):
        summaries = {
            side: receipt["payload"]["splits"][split] for side, receipt in receipts.items()
        }
        deltas, paired = {}, {}
        for metric in metrics:
            before = summaries["baseline"]["metrics"][metric]
            after = summaries["candidate"]["metrics"][metric]
            deltas[metric] = None if before is None or after is None else after - before
            values = [
                delta
                for row in queries
                if row["split"] == split and (delta := row["metrics"][metric]["delta"]) is not None
            ]
            paired[metric] = {
                "improved": sum(value > 0 for value in values),
                "regressed": sum(value < 0 for value in values),
                "unchanged": sum(value == 0 for value in values),
                "count": len(values),
            }
        splits[split] = {**summaries, "candidate_minus_baseline": deltas, "paired_counts": paired}
    payload = {
        "format": 1,
        "kind": "paired_ranking_comparison",
        "comparison_policy": "paired-ranking-replay-v1",
        "scorer": SCORER_VERSION,
        "suite_sha256": digest(suite),
        "label_origin": suite.label_origin,
        "cutoff": suite.cutoff,
        "systems": {
            side: {
                "system_id": receipt["payload"]["system_id"],
                "system_manifest_sha256": receipt["payload"]["system_manifest_sha256"],
                "predictions_sha256": receipt["payload"]["predictions_sha256"],
                "evaluation_sha256": receipt["sha256"],
            }
            for side, receipt in receipts.items()
        },
        "semantic_acceptance": "not_established_by_paired_replay",
        "uncertainty": "not_estimated_fixed_suite_description_only",
        "splits": splits,
        "queries": queries,
    }
    if statistics:
        payload.update(
            format=2,
            comparison_policy="paired-ranking-replay-with-statistics-v1",
            uncertainty="reported_under_unverified_query_independence_and_exchangeability",
            statistics=_comparison_statistics(suite, rows),
        )
    return {"payload": payload, "sha256": hashlib.sha256(_canonical(payload)).hexdigest()}

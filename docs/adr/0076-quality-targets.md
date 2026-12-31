# ADR-0076: Numeric quality targets before candidate evaluation

Status: ACCEPTED as targets; no candidate has been measured. Owner: maintainer. Date: 2026-12-25.

The maintainer accepted sections 1 to 6 on 2026-12-25, before any candidate ran on
held-out cases. The [acceptance note](#acceptance-2026-12-25) lists what that settles.

## Context and decision criteria

[ADR-0015](0015-quality-gates.md) requires frozen targets before model selection (R53).
The only recorded numbers gate the public diagnostic of eight queries, at cutoff 3 with
recall 1.0, MRR 0.8, nDCG 0.8 and abstention 1.0. Those cases are public, and even 8 of
8 successes only shows a success rate above 0.68 (95% Wilson interval).

Facts from the code that shape the targets:

- `evaluation.py` computes recall@k, MRR@k, graded nDCG@k and the abstention rate on
  unanswerable queries, per split. It has no language field, no query category, no
  interval and no significance test.
- A suite holds at most 200 documents, 500 queries and 20,000 judgments, and every
  query judges every document. `evaluate local` runs at most 32 documents and 32
  queries. `evaluate replay` and `evaluate compare` accept predictions from any runner.
- Extraction rejects a quotation that is not in the source. It does not check that the
  quotation supports the statement, and it does not check that an identifier in the
  subject, object or statement occurs in the quotation.
- One invalid claim fails the whole enrichment job. A document over 16,000 characters
  is refused.
- A briefing is a digest of accepted assertions. No model writes it.
- Hybrid search has no distance threshold, and no encoder or reranker has an
  answerability rule.

Criteria: the consequence of a failure decides how hard a limit is. A target must be
something the number of cases can show. One person labels the cases. The cases are not
public. English and German are judged separately. Every look at held-out results spends
part of their value. A model must beat a rule-based baseline to be worth its cost.

## Alternatives, including no change

| Option | Consequence | Decision |
| --- | --- | --- |
| No change | BRF-2, BRF-3, BRF-5, INF-4, RET-4 and RET-9 stay blocked. No quality claim is possible, which is safe | Valid fallback if the labelling cost is refused |
| Extend the public targets of 1.0 to held-out cases | One ambiguous label fails every candidate, so the target would be renegotiated after a result | Rejected for usefulness targets, kept for identifiers |
| Set targets after a first held-out run | Targets chosen after a result prove nothing | Rejected |
| Only "not worse than the baseline" | A weak baseline lets a weak model pass | Rejected as the only gate |
| A model judge labels the cases | Adds a second unvalidated judge ([ADR-0025](0025-frozen-offline-quality-diagnostics.md)) | Rejected |
| Claim at most 1% critical errors | Needs 299 documents without a failure per language | Not selected, about twice the labelling |
| Claim at most 5% critical errors | Needs 59 documents per language | Not selected, too weak for a false cited statement |
| **Zero tolerance where one failure misleads, absolute floors plus a paired gain elsewhere** | Needs about 120 hours of labelling (estimate below) | Proposed |

## Proposed decision

### 1. Unit, languages and reporting

1. English and German are separate. Each language has its own suite, labels and result.
   No value is pooled, and a candidate passes only if both languages pass. A case takes
   the language of its document and query. Cross-language cases are reported, not gated.
2. A safety limit counts documents, not claims: a document fails if any of its claims
   fails. Claims from one document are not independent.
3. Every proportion is reported as k of n with its 95% Wilson interval. A gate reads the
   observed value unless it names a bound. A missing population is a failed gate.

### 2. Safety limits: one failure is one too many

A **critical claim** is one of these: the quotation contradicts the statement or the
polarity is wrong; an identifier, version, number or date in the subject, object or
statement is not in the quotation; or the statement gives a property to the wrong entity.

| Limit | Value, per language | What it shows |
| --- | --- | --- |
| Critical claims | 0 in 150 documents that have at least one proposed claim | True rate of affected documents below 1.98% (95%, one-sided) |
| Invented identifiers, enforced | A proposal is refused when a token with a digit in subject, object or statement is absent from its quotation, after NFKC and case folding | By construction. Not built |
| Fabricated quotations | Refused by the existing span check | Existing code, no statistic needed |
| Exact identifiers in retrieval | Recall@10 of 1.0 on 150 identifier queries | No miss seen; below 1.98% if queries are independent |

The claim set holds 170 documents with key claims and 30 with nothing to claim. A
candidate that proposes claims on fewer than 150 documents has not shown the limit and
fails.

A failure here is not averaged away. It blocks adoption until the cause is fixed and a
new confirmatory run passes. The human review of proposals stays; it does not lower
these limits.

### 3. Usefulness targets

Cutoff k = 10. A query has at most ten documents with a positive grade. Grades: 3
answers the query, 2 answers part of it, 1 is needed context, 0 is anything else,
including a document that only shares the topic.

| Target, per language | Value | Population |
| --- | --- | --- |
| Recall@10, mean | at least 0.85 | 100 answerable queries |
| nDCG@10, mean | at least 0.70 | same |
| MRR@10, mean (the suite format requires a value) | at least 0.70 | same |
| Gain over the baseline, nDCG@10 | at least 0.05, and two-sided paired randomization test p < 0.05 | same |
| Abstention on unanswerable queries | at least 0.90 | 50 unanswerable queries |
| Documents with an unsupported claim | at most 7 (143 of 150 has a Wilson lower bound of 0.907) | at least 150 documents with claims |
| Extraction completion: the job ends `proposed` or `abstained` | at least 0.95 | all extraction documents |
| Extraction coverage: key claims found with right polarity and supporting quotation | at least 0.60 | up to 3 labelled key claims per document |
| Abstention on documents with nothing to claim | at least 0.90 | 30 documents |
| Omission of key claims labelled critical | at most 0.10 | the critical key claims, at least 59 |
| Briefing omission of must-include events (from BRF-3) | at most 0.10, and no critical event | at least 59 events |

The values come from consequences, not from a measurement. A missed search result is
invisible to the operator, so recall has the highest floor. A missed claim leaves the
document searchable and states nothing false, so coverage has a low floor. An irrelevant
hit for an unanswerable query costs reading time. The floors for recall, nDCG, MRR,
coverage and omission are judgements. They may be changed once, by a dated note that
uses development results only, before the first held-out run.

A retrieval candidate that has no answerability rule fails the abstention target.
RET-9 therefore precedes hybrid adoption.

### 4. Baseline

The ranking baseline is the token-overlap policy version 1 in `quality.py`. It is
rule-based, exists and can be replayed. It is not the product search. The product's
PostgreSQL search requires every unquoted word, so natural questions often return
nothing, and a gain over it would be easy to show. Its results on the same suites are
recorded beside the baseline, and no retrieval configuration may find fewer exact
identifiers than it does. Extraction has no rule-based baseline: it is gated by the
limits above alone.

### 5. Regression tolerance

A new model, prompt, template or retrieval configuration is compared with the accepted
one on the same suite. It is refused if, in either language: a safety limit fails; mean
recall@10 or nDCG@10 falls by more than 0.03; or a proportion target has more than two
net additional failed cases. It must still meet the targets of sections 2 and 3. It need
not repeat the gain over the baseline. This is a tripwire on observed values. Showing that a
configuration is at most 0.03 worse would need about 430 queries (one-sided 5% level,
power 0.8, sd 0.25).

### 6. Custody of held-out cases

1. The owner writes the queries and labels. No AI assistant and no candidate drafts,
   reads or labels a held-out case.
2. Cases, labels and predictions stay outside Git, encrypted at rest, on storage that
   agent sessions cannot read. No held-out text goes to a remote service.
3. Before the first candidate run, a dated record stores the canonical suite digest
   (`evaluation.digest`), the targets, the baseline policy, the candidate identities and
   the labelling rubric. A digest reveals no case.
4. Retrieval labels are frozen before any run. Judgments use a pool of the top 10 of
   every system compared. Unpooled documents get grade 0. A later candidate's unjudged
   top-10 documents are judged, without knowing the system, before scoring. That creates
   a new suite digest, and baseline and accepted system are scored again on it. Claim
   labels are made after a run, from the frozen rubric.
5. Each held-out set allows three confirmatory runs, each listed in a ledger, including
   failed ones. After the third run the set becomes development data. A case whose
   result was inspected to change code, a prompt or a threshold moves to development
   and is replaced.
6. Development data is separate: 30 queries and 20 documents per language. Thresholds
   of an answerability rule are fitted there only.
7. Two weeks after labelling, the owner labels 10% again without the first labels and
   records the agreement. This measures consistency, not independence.

## What the number of cases can show

The script for this section uses the standard library and was run on 2026-12-25. It is
kept outside the repository. Intervals assume independent cases; cases that share a
source or topic make the real uncertainty larger.

Cases without a failure that exclude a failure rate (95%, one-sided, exact,
`n = ln(0.05) / ln(1 - rate)`):

| Rate | 10% | 5% | 2% | 1% | 0.5% |
| --- | --- | --- | --- | --- | --- |
| Cases | 29 | 59 | 149 | 299 | 598 |

95% two-sided intervals:

| Observed | Wilson | Clopper-Pearson |
| --- | --- | --- |
| 45 of 50 | 0.786 to 0.957 | 0.782 to 0.967 |
| 90 of 100 | 0.826 to 0.945 | 0.824 to 0.951 |
| 143 of 150 | 0.907 to 0.977 | 0.906 to 0.981 |
| 90 of 150 | 0.520 to 0.675 | 0.517 to 0.679 |
| 150 of 150 | 0.975 to 1.000 | 0.976 to 1.000 |

Smallest paired difference of a mean metric found with power 0.8 (normal
approximation). The standard deviation of the per-query differences is an assumption
until development data measures it:

| Queries | sd 0.15 | sd 0.25 | sd 0.35 |
| --- | --- | --- | --- |
| 50 | 0.059 | 0.099 | 0.139 |
| 100 | 0.042 | 0.070 | 0.098 |
| 200 | 0.030 | 0.050 | 0.069 |

So with 100 queries and sd 0.25, a true gain of 0.05 passes the baseline gate about
half the time. A gain of 0.07 passes about four times in five, per language. The 95%
half width of a mean with sd 0.3 is 0.059 at 100 queries, so a floor is not sharp.

For a yes or no metric per query, the exact McNemar test with a 5% loss rate finds a net
difference of 0.23 at 50 queries, 0.142 at 100 and 0.089 at 200.

Three independent looks at a one-sided 2.5% level give a 7.3% chance of at least one
false pass, five give 11.9% and ten give 22.4%.

Labelling estimate, not measured: 12 minutes per query with its pool, 7 minutes per
document with claims, 1 minute per document without. Per language this is about 30 hours
for 150 queries and 21 hours for 200 documents, and development data adds about a fifth.
Identifier queries are generated by script and checked by literal match.

## What must be built

No code change is part of this record.

| Item | State |
| --- | --- |
| Per-language results | No code needed: one suite per language. Nothing verifies the declared language |
| Exact identifier recall | The scorer suffices with a separate identifier suite. A generator script is missing |
| Held-out execution | A runner beyond 32 documents and 32 queries, or an external producer of replay predictions |
| Product PostgreSQL predictions | No runner |
| Wilson intervals, paired randomization test, run ledger | Not computed or recorded by any code |
| Claim support, critical claims, coverage, completion, claim abstention, omission | No scorer. Needs a private label format bound to prompt and response hashes, and a scorer |
| Invented identifier refusal | No check in `intelligence.py`. It changes accepted output, so it needs its own change |
| Briefing omission | No briefing evaluator. Waits for BRF-3 |

On acceptance, the STPA constraints and the verification plan (E24, E27, E29) get these
limits.

## Consequences, blast radius and rollback

Acceptance changes documents only. It can keep every model out for a long time: zero
critical claims in 150 documents is a hard limit for a small local model. That is the
intended result when it cannot meet it. Opt-in proposal generation with human review
stays as it is, without a quality claim.

The token check refuses correct proposals that reformat a date or number. Those count
against completion or coverage.

Rollback: supersede this record with a new one. Never lower a value after seeing a
held-out result for the same candidate; a changed target needs new held-out cases and
keeps the earlier result.

## Verification and limits

Nothing here is verified by a candidate run. One person who also develops the code
labels the cases, so the labels are separate from the candidate, not independent in the
sense of E24. A corpus of at most about 130 documents at 150 queries does not show
recall on a large corpus. Latency and resource targets are out of scope.

## Sources

- E. B. Wilson, "Probable inference, the law of succession, and statistical inference",
  1927.
- C. J. Clopper and E. S. Pearson, "The use of confidence or fiducial limits illustrated
  in the case of the binomial", 1934.
- L. D. Brown, T. T. Cai and A. DasGupta, "Interval estimation for a binomial
  proportion", 2001.
- J. A. Hanley and A. Lippman-Hand, "If nothing goes wrong, is everything all right?",
  1983.
- Q. McNemar, "Note on the sampling error of the difference between correlated
  proportions or percentages", 1947.
- M. D. Smucker, J. Allan and B. Carterette, "A comparison of statistical significance
  tests for information retrieval evaluation", 2007.
- K. Järvelin and J. Kekäläinen, "Cumulated gain-based evaluation of IR techniques",
  2002; the exponential gain used by the scorer follows C. Burges et al., "Learning to
  rank using gradient descent", 2005.
- C. Dwork et al., "The reusable holdout: preserving validity in adaptive data
  analysis", 2015.
- H. Rashkin et al., "Measuring attribution in natural language generation models",
  2021, and T. Gao et al., "Enabling large language models to generate text with
  citations", 2023, for support judged against the cited passage.

## Acceptance (2026-12-25)

The maintainer accepted the proposed decision without a change to any value. No held-out
case, label or result existed then. The public encoder diagnostic had already run on other
cases; no value was derived from it.

The maintainer also settled these points:

- Labelling is done in two steps: queries for retrieval first, documents with claims only
  when an extraction model is a candidate. Ten labelled cases first check the time estimate.
- The maintainer labels alone. A second, independent person is needed before a quality claim
  is published, not before a local adoption.
- A model that misses a target stays optional, with human review, and is not called adopted.
- The refusal of a claim whose identifier or number is not in its quotation is a separate
  code change.

Open work is in the [backlog](../implementation-backlog.md#briefings-and-quality): the
held-out cases (BRF-2), the scorers and the run ledger (BRF-6), and the refusal (ENR-8).
The limits are in the [STPA](../assurance/stpa.md#accepted-quality-targets-2026-12-25) and in
E24, E27 and E29 of the [verification plan](../testing/verification-plan.md).

Successor note (2026-12-25): [ADR-0079](0079-numbers-in-the-quotation.md) builds the refusal
of section 2 and defines its token rule. That closes ENR-8.

## Successor decision: optional offline statistics (2026-12-31)

The original context and implementation table above describe this accepted
record's earlier state. [ADR-0065](0065-paired-ranking-comparison.md) selected
descriptive replay for its increment; its original format and default remain.
This successor implements the interval/paired-test part of the accepted targets
through [explicit opt-in statistics](../local-quality.md#opt-in-query-level-statistics).

Alternatives were no change, automatic statistics on every comparison, or an
explicit versioned option. No change leaves the accepted calculations manual;
automatic statistics changes existing receipts and can suggest inference for
known repeated observations. Select the explicit option: format 2 retains the
descriptive content, adds no adoption gate and records its separate method policy.
Keeping existing consumers stable, refusing known shared units, bounding work and
making numerical assumptions reproducible are the decision criteria.

Use Wilson 95% intervals only for binary unsupported-query abstention. Fractional
ranking means are not binomial trials. For the two-sided paired nDCG test,
compare exact integer-scaled binary64 differences with equality included. This
avoids an arbitrary floating-point epsilon. Enumerate at most 12 nonzero pairs;
larger populations use 9,999 replacement sign draws at fixed seed 0, with a
plus-one estimate. This bounds work under the existing 500-query ceiling;
unbounded enumeration is unsuitable there. The policy records the sampler and
Python runtime, counts, seed, tie rule and exact/sampled distinction. The sampled
estimate is not an exact p-value and does not settle a near-boundary decision.

Statistics refuse repeated declared leakage groups and normalized duplicate
query text, rather than silently treating them as independent. Actual
independence, exchangeability, language and label custody remain unverified.
The frozen external evaluation protocol still governs correlated observations,
stopping rules and candidate decisions. None of the accepted targets changes.

Blast radius is the optional offline comparison receipt and its fixed refusal
codes; input schemas, default receipts, database state, inference, route policy
and permissions are unchanged. Rollback uses the default comparison for format-1
consumers and retains prior receipts/method identities; it never replaces an
earlier analysis after inspecting results. No candidate is qualified, and BRF-6's
ledger, execution, identifier generation and remaining scorer obligations stay open.

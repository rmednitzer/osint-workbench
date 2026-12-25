# ADR-0079: Refuse a claim whose number is not in its quotation

Status: ACCEPTED for proposals of every generator route. Date: 2026-12-25.

## Context

A model proposes a claim with a quotation. The worker located the quotation in the source
and stored the claim. It did not compare the two. On synthetic text it stored a proposal
about CVE-2026-99999 with a real quotation about CVE-2026-12345, and one about version 4.3
with a quotation about 4.2.10.

The quotation could also be cut. The source said CVE-2026-12345, the claim said
CVE-2026-1234, and the quotation ended after that digit. It was found in the source, so the
false identifier looked quoted.

[ADR-0076](0076-quality-targets.md) requires a refusal when a token with a digit in the
subject, object or statement is absent from the quotation, after NFKC and case folding.
This record settles what a token is and what happens to the job.

## Alternatives

| Option | Consequence | Decision |
| --- | --- | --- |
| No change | Only the human review stops an invented version with a real source | Rejected |
| Search the token as text in the quotation | "1.2" is found in "1.2.3" | Rejected |
| Split at spaces only | "1.25" is not found in "nginx/1.25", and "CVE-2026-12345's" is not found at all | Rejected |
| **Compare whole tokens, joined as in versions, dates, addresses and identifiers** | Refuses a longer, shorter or reordered number. Also refuses a correct reformatted date | Selected |
| Also accept known equivalents, for example 3 January 2027 for 2027-01-03 | Needs rules per language, and 03/04/2027 has two meanings | Deferred until development cases show the cost |
| Drop the refused claim and keep the others | Keeps more claims, but hides that the model invented something. The stored result has no place for the count | Rejected |
| **Fail the whole job** | The rule for every other invalid claim. The failure is visible and counts against completion | Selected |

## Decision

1. A token is a run of letters and digits, joined by one `.`, `-`, `:`, `+` or `~`, by `::`
   or `_`. A comma, slash or apostrophe joins only two digits. An address can begin with `::`.
2. Both sides are normalized with NFKC and case folding, with these additions:
   - Invisible characters, and marks on a digit, are removed.
   - A power, footnote mark or fraction is kept apart from a digit beside it. NFKC alone
     turns "CVE-2026-1234¹" into CVE-2026-12341.
   - Hyphens and dashes are equal. In the quotation a dash also separates, because it can
     mean a range: "1.2–1.4" holds 1.2 and 1.4.
3. Each token with a digit in the subject, object or statement must be a token of the
   quotation. A token that the quotation cuts out of a longer one in the source does not
   count. The worker therefore prefers an occurrence of the quotation that does not begin or
   end inside a token, and takes the first one if there is none.
4. One refused claim fails the job with `CLAIM_NUMBER_NOT_QUOTED`. Nothing is stored, and the
   job is not repeated by itself. The code shows no source or model text.

The check runs after the model has answered, in the code that the native, local API and
governed cloud routes share. The prompt, the output schema and their version do not change.
The prompt does not ask the model to copy numbers unchanged. Whether that helps is a question
for development cases (BRF-2), because a new prompt version changes the identity of queued work.

## Consequences and blast radius

Only new proposals are affected. Stored proposals and reviews stay as they are and are not
checked again, so a reviewer must still compare numbers in older ones. There is no schema,
grant, dependency or MCP change.

A model that reformats dates or adds a year now fails jobs that passed before. The share is
not known, because no model is adopted. `health` counts these jobs as failed until an
operator acknowledges them.

The rule also refuses a claim that copies only a part of a longer token:

| Source | Refused in the claim |
| --- | --- |
| `CVE-2026-12345-Schwachstelle`, `TLS-1.3-Verbindungen` | CVE-2026-12345, 1.3 |
| `v4.2.10`, `4.2.10-Version` | 4.2.10 |
| `10.0.0.1:443`, `10.0.0.1/24` | 10.0.0.1 |
| `2026-01-03T10:00Z` | 2026-01-03 |
| `cpe:2.3:a:vendor:server:4.2` | 4.2 |

The text `4.2.10-rc1` has the same form as `4.2.10-Version` and names another version, so no
simple rule separates them. German compounds make this more frequent in German sources, and
the targets of ADR-0076 apply per language. The development cases must show the share before
the rule is relaxed (ENR-9).

## Verification and limits

`tests/test_core.py` covers the token rule on both sides of each boundary.
`tests/test_intelligence.py` runs the worker on PostgreSQL 18 with an invented number in each
field, a reformatted date, a number from elsewhere in the source and a cut quotation.
Forty-six single faults in the check were each found by a test. About 1.1 million random
comparisons with a separate rule for ASCII text found no number that was accepted wrongly.

The check shows that a number occurs, not that the claim is true. It does not find:

- a number of the quotation that is given to the wrong product or meaning
- a lost sign, unit, currency or comparison, such as "before 4.2" for "from 4.2"
- a number written as a word
- a number that the source breaks with a space or line end: "10 000" holds 10
- an invented name without a digit

Human review stays required, and the limit of no critical claim in 150 documents in ADR-0076
stays unmeasured.

## Rollback

Install the previous version. It reads everything that this version stores.

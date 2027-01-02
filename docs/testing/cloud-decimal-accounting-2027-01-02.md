# Cloud charge rounding and cap admission, 2027-01-02

**A reservation one billionth above the cap passed under eight-digit
rounding on the earlier revision.** The same input now produces
`BUDGET_EXHAUSTED` and a denial with zero reserved. An exact fit still
passes. The check used a recording connection and synthetic amounts.
It establishes no actual charge.

## What changed

At `ac36031f903e07d383712549993a3186a386c9a4`, set decimal precision
to eight and round down in the calling context. Exposure of
`0.999600001` plus `0.000400000` became `1.0000000`, which fit a cap
of `1.000000000`. The default context correctly denied it. Raising
an exception for inexact arithmetic could interrupt a calculation.

The [ledger](../../src/osint_workbench/cloud.py) now copies a
38-digit context for each calculation. A count of up to 19 digits
times a price of up to 15 digits leaves room for both terms.
The final ceiling applies to their sum in currency units, once at
nine decimal places. The comparison against existing exposure uses
the same precision. The route lock and earlier-attempt rule are
unchanged. See [the operating procedure](../cloud-routes.md#check-a-cap-boundary).

## Checks on the installed wheel

- [Three regression cases](../../tests/test_cloud.py) covered pricing,
  an exact fit and a one-unit overrun. On the earlier code, the exact
  fit passed and the other two failed. On the candidate all three passed.
  For 1,000 input bytes and 1,000 output tokens at respective rates of
  `0.400000001` and `0.000000001` per million, the reservation changed
  from `0.000400000` to `0.000400001` under the short precision.
- An independent calculation represented each rate in billionths per
  million. Multiply by each count, add, then divide by one million
  rounding up to the next integer only for a nonzero remainder.
  Five rate pairs and seven count pairs gave 70 comparisons across
  reservations and reported usage. These included zero prices on one
  side, the largest permitted rates and a numeric input count of
  `2^63 - 1` without allocating a request of that size.
- In the generator, a synthetic request occupied 232 bytes. With
  32,768 output tokens allowed at those same example rates, the
  reservation was `0.000092801`. At exposure `0.999907199` one simulated
  send completed. At `0.999907200` the generator stopped before sending.
  A prior unresolved attempt still took precedence and also blocked
  sending. The connection recorded the requested transitions.
- Repeat the calculation and generator checks at default precision,
  rounding down at eight digits, rounding up at five and trapping
  inexact and rounded operations at eight. All four settings agreed
  on each interpreter and preserved the caller's flags.

## Revision and limits

| Input | Commit or SHA-256 |
| --- | --- |
| Tested code | `eef528b2b282cfc30ecea4f999488262d1bdced5` |
| [Lock](../../uv.lock) | `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d` |
| Wheel | `8676aa1d374fa5a2e654ee61245c467f35296e4d70c4c03f0e863b273d1b7db5` |
| Source distribution | `8d1ae7d057906ae172573348d6f9a037e4c4d370f96d35d41b51b2b0dd320dc0` |

CPython 3.12.14 and 3.14.4 each collected 2,708 cases. Each source and
installed run passed 1,875, skipped 31 without PostgreSQL and deselected
802 integration cases. The focused selection passed 60 and deselected
112 on each. These counts overlap. Markdown edits overlapped the first
source run. The installed runs used a stable checkout. Both offline
builds reproduced the wheel tested and the same source distribution.

The configured lint, format, static, repository and publication checks
passed. A separate direct mypy check on `cloud.py` reported the same
missing jsonschema type information on both revisions. A local
verification script initially expected the file count of a different
tree. Comparing the complete path set with the base and the reviewed
changes confirmed all 523 files. No product gate changed.

The input, connection and provider response were synthetic. PostgreSQL
locking, actual settlement, invoice correctness and full
[E42](verification-plan.md#e42-budgetaccounting-concurrency-and-currency)
remain outside this comparison.

# Local network/privacy candidate trials: 2026-12-29

Status: bounded **uncommitted candidate trials**, not final-commit or hosted
acceptance. The application/source baseline is `5ad851d2`; the unchanged
application matches the retained reviewed wheel below. Test/helper hashes bind
these trials. A commit-bound build and qualification, plus current hosted gates,
are required before integration. Full E09
remains **NOT RUN**; ACQ-11 and SEC-22 remain open.

| Actual trial | Passed | Failed | Skipped | Reported warnings |
| --- | ---: | ---: | ---: | ---: |
| Complete new source module, CPython 3.12.14 | 5 | 0 | 0 | 0 |
| New module first, then existing DNS policy, native TLS transport and API transport in one process | 79 | 0 | 0 | 0 |
| Complete module with retained installed wheel, CPython 3.12.14 | 5 | 0 | 0 | 0 |
| Complete module with retained installed wheel, CPython 3.14.4 | 5 | 0 | 0 | 0 |
| Authoritative retained-builder source canary repeat, non-isolated CPython 3.12.14 | 4 | 0 | 0 | 0 |
| Separate private post-TLS assertion-injection control | 0 | 1 expected | 0 | 0 |

The injected failure is not a normal pass. Its real JSON-HTTPS test body completed
successfully before the private hook forced the failure; pytest then returned 1.
All four synthetic TLS/config environment values were restored after both the
normal and failing sessions, and both keylog canaries remained absent/unchanged.

## Exact application and test inputs

- Retained wheel SHA-256:
  `51ce8240d7007faf88ecedd56aee08e21862dd1dd215bcfce41a56900488159a`.
- Unchanged lock SHA-256:
  `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d`.
- Test SHA-256: `1e67a242aac43fac852a10fe3b86edf55ee13e0b0f2781ca1c3ebae6b36171b9`.
- Helper SHA-256: `4f36af55f3a8c6e1c6fab547b6bb7aa2f5343129bc891ecaad2e6120285412bf`.

All 72 application files matched committed `5ad851d2`, the wheel and each retained
installation. Each installation had 103 exact active locked versions, 82 valid
application RECORD entries and identical normal/isolated application/parser
origins. Complete wheel METADATA/licence bytes matched; this is byte continuity,
not a new licence clearance. The installed application trees, including existing
bytecode, stayed identical after tests. No installation, sync or PYTHONPATH mask
was used for either retained environment.

Clients were CPython 3.12.14 / OpenSSL 3.5.8 and CPython 3.14.4 / OpenSSL 3.5.6;
certificate commands used OpenSSL 3.5.7. httpcore was 1.0.9, distinct from
transitive httpcore2. The disposable native fixture was PostgreSQL 18.7 with
pgvector 1.0.0, core 17/profile 6, exact migration digests and projection ACL.
No database was used by the four-case canary phases.

## Observed boundaries

The direct HTTP and shared JSON HTTPS cases first prove an explicit HTTPProxy
request reaches an owned trap in absolute form and returns its unique body.
Production direct exchanges then return exact bytes without another proxy
connection; public numeric pin, original Host and HTTPS SNI match. ALL_PROXY
contains an HTTP trap, so no SOCKS interoperability is claimed.

The native feed/start -> auth/step -> feed/end chain uses three real spawned
resolver children. The peer advances the authored phase before its second
redirect. The changed-public case makes three validated numeric dials, three TLS
connections and three original-origin requests. The mixed terminal answer
`[new-public-pin,127.0.0.1]` returns `DESTINATION_BLOCKED` after only two dials,
TLS connections and requests; no terminal route or private exception exists.
Exact resolver host/port/phase, SNI, Host/URI and bytes are asserted independently.
Only OS/NSS answer production and final public-numeric-to-owned-peer routing are
authored. `validate_url`, real resolver spawn/bounded JSON IPC, whole-answer
public-address policy, `_PublicBackend`, redirects and native TLS remain real.
Only the authored CA is added to a default context retaining certificate and
hostname verification. The JSON pool continues to refuse API redirects.

The normal CLI sequence uses genuine collector credentials and DB/CAS dispatch:
explicitly selecting the authored sentinel reads and admits one feed document
through the real isolated parser; exact IDs, text, raw bytes and rows match.
Valid empty manual/due feed lists return exactly unconfigured without source
traffic. A valid disabled ApiSource with auth none performs real collector
validation/lock/disable SQL, then returns disabled without source dispatch or
new run/document/CAS effects. Expected disable SQL is allowed. Selecting the
same sentinel with an armed CPython audit denial returns the existing typed
configuration error before dispatch. Unselected commands never open that exact
named file. No application catalogue/default-HOME/XDG rule is invented; this
is not absence-of-all-inventory-discovery or OS/C-library confinement proof.
The wrapper is an instrumented `-I -B` normal module path via runpy, not an
unwrapped console script. Its parser child and application origins remain real.

## Harness controls, failures and cleanup

Before certificate generation/client contexts, one module-local restored
MonkeyPatch context removes only SSLKEYLOGFILE, SSL_CERT_FILE, SSL_CERT_DIR and
OPENSSL_CONF. Explicit synthetic-only environments are supplied before child
startup. A non-isolated positive context created its owned 54-byte keylog header
and loaded the unique owned CA. An invalid owned OpenSSL config made the separate
req control fail as expected. Default path selection and CA loading do not prove
absence of every native lazy trust-directory read. No general pre-import,
provider, kernel or OS configuration isolation is claimed.

The first canary used stdin orchestration without a contemporaneously retained
builder; that environment-selection provenance remains **Unverified**. The
separate authoritative repeat used retained builder/runner hashes captured before
launch and exact synthetic child intents saved before Popen. Original results
were preserved, not reconstructed as stronger proof. Private logs include the
separate expected assertion failure. No keylog contents or private keys were
printed or copied into this receipt.

The initial source-leakage launcher failed before pytest/DB admission because its
minimal PATH omitted the Docker CLI. Using the verified absolute executable path
fixed that private harness, and the complete 79-case run then passed. Cleanup
inventory initially rejected ordinary pytest symlink aliases and inaccessible
zombie FD directories; corrected read-only classification retains links without
following them and excludes dead processes from live-FD inspection. Original
harness failures and corrected inputs are retained separately; no product check
or assertion was weakened.

After four serial native trials, all 60 recorded pytest/CLI/resolver PIDs were
absent. Both authored source locks and the task lock were available; no owned
live FD or unknown marker remained. Exact core/profile digests, view owner and
reader-only column ACL stayed unchanged. No temporary database/role/default ACL
or other fixture connection remained. Two authored sources, one document,
snapshot, job and run were retained under normal disposable fixture custody;
no manual data/history cleanup or Docker lifecycle change occurred. All passed
basetemp outputs and their hash/inode manifest were retained. No deletion was
needed. Monitored native trials stayed above the 1.5 GiB floor.

No Internet DNS/provider, public PKI, real deployment catalogue, MCP client,
operational deployment or full-scenario qualification follows. Existing numeric,
fallback, credential, wrong-peer/expiry and OAuth cases retain their separate
coverage; this receipt names only the cases actually run above. Reverting the
eventual test/docs change removes checks/receipts only; disposable native rows
and store files still require ordinary owned fixture cleanup, never operational
data cleanup. Exact committed build/installed LTS/full-source/hosted gates remain.

## Committed qualification successor 2026-12-29

This successor records the completed local qualification of code commit
`9408ba7fcf16d38331215f6814b2377cb8adc060`, tree
`df58ca0d2980e7fec156007645a7584f3a012fe6`, with parent
`5ad851d2ee63c93fb4de5ac50205062f5d907ca1`. The preceding trial history is preserved
unchanged. This closes ACQ-23's bounded installed-profile receipt condition, not
full E09 or the Internet/provider and OS/client obligations of ACQ-11/SEC-22.

| Actual committed selection | Passed | Failed | Skipped | Warnings |
| --- | ---: | ---: | ---: | ---: |
| CPython 3.12.14: complete new module first, then DNS policy, native TLS transport and API transport, one process | 79 | 0 | 0 | 0 |
| CPython 3.14.4: same complete ordered installed selection | 79 | 0 | 0 | 0 |
| Full source nonintegration | 1,864 | 4 | 0 | 0 |

Both installed selections include all five new matrix cases first: direct HTTP,
shared JSON HTTPS, changed-public TLS redirects, mixed-answer refusal and the
normal CLI empty/disabled/named-file controls. They use the actual installed
application with real disposable PostgreSQL 18.7 and pgvector 1.0.0. No selected
case was deselected. Full source additionally deselected 792 integration cases;
its four failures are exactly the recorded systemd parameter cases refusing
`/run/systemd/` creation. Exact node/diagnostic comparisons and 13 unchanged
test/template inputs bind that baseline. The source command exited 1 and is not
a fully green result. Hosted native/full acceptance remains a per-PR gate before
integration; no hosted result is established here.

Exact committed inputs:

- Wheel SHA-256: `51ce8240d7007faf88ecedd56aee08e21862dd1dd215bcfce41a56900488159a`.
- Sdist SHA-256: `1b3dfa9c8257dc8b8842214f8a3726611ebd643aed7a873cbe03052f8012ed66`.
- Lock SHA-256: `de380613422259264c68156511ed95bd4338b101ce4b793e5e9e43177bc2a40d`.
- Test SHA-256: `1e67a242aac43fac852a10fe3b86edf55ee13e0b0f2781ca1c3ebae6b36171b9`.
- Helper SHA-256: `4f36af55f3a8c6e1c6fab547b6bb7aa2f5343129bc891ecaad2e6120285412bf`.

Offline uv 0.14 performed the hash-constrained isolated build. The safe sdist
contains all 515 exact tracked source members plus PKG-INFO; the wheel has 77
members with verified RECORDs. Complete metadata/licence bytes and the application
wheel remain unchanged. Both retained installed environments passed fresh checks
of 103 active exact pins, all 82 application RECORD entries, normal/isolated
application/parser origins and application bytes before and after the runs.
This is byte/runtime continuity, not new licence/native/model clearance.
All five repository/static/Ruff/publication checks passed with zero publication
findings against the actual external private denylist and exact artifacts/range.

After the installed phases, all four accepted raw/text files were available in
both phase stores. Final core 17/profile 6 history digests and the exact projection
owner/reader column ACL remained unchanged. The qualifier waited all owned test
children and released the fixture with no other sessions, temporary roles or
databases, owned children or held task-lock descriptors. No manual database/history
cleanup, Docker lifecycle change or output deletion occurred; the accepted object
files, original failed source outputs and earlier trial records remain retained.
This release describes completed qualification only and grants no later fixture
use or operational authority. A private generic-report metadata adaptation error
was corrected after the runs; its original diagnostic is retained, with no test
rerun or weakened assertion.

Only authored OS/NSS answers and final validated numeric-to-owned-peer routing
are substituted. Native TLS identity, real spawned bounded resolver IPC,
whole-answer policy and normal instrumented CLI/parser/collector/store paths
retain the limits described above. No real Internet DNS/provider, public PKI,
unwrapped console, complete inventory-discovery, arbitrary MCP client, kernel
confinement or operational deployment claim follows. Full E09 remains **NOT RUN**;
ACQ-11 and SEC-22 stay open.

This note binds the tested code commit and its archive, not a future documentation
successor's sdist. A documentation-only successor needs its own Markdown,
publication and source/archive continuity checks; unchanged runtime inputs permit
reuse of these named tests without relabelling their execution commit. No product,
SQL/grant, dependency, CI, service, model/provider or deployment change is included.

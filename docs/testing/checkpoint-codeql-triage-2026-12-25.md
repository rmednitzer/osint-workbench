# Streamed checkpoint CodeQL dispositions, 2026-12-25

Python analysis `2486444857` of pull request 102 at
`e147ea5e9ae17799531c27e081b7a7f5f44bd72f` reported alerts 77 to 80, `py/path-injection`, in
`src/osint_workbench/recovery.py` after [ADR-0078](../adr/0078-streamed-checkpoints.md)
changed it. The review read the source of every data flow in the analysis.

| Alert | Source in the analysis | Reviewed input |
| --- | --- | --- |
| 77 | The `--file` argument of `checkpoint` | New. The operator names the output. The command tests whether the name exists, then creates one new private file in a directory opened without following a link |
| 78 | The `--file` argument of `restore`, `purge` and `gc`, and `restore --policy-file` | The read of alert 18, now in a helper: no link, only a regular file, a size limit and an expected digest that the operator supplies |
| 79, 80 | `OW_EVIDENCE_ROOT`, read by `restore` | The parent open and the exclusive creation of alerts 20 and 19. Objects are named by verified digests |

A probe called the installed wheel on Python 3.12 and 3.14. The reader refused a link, a
pipe, a directory, a device and a file one byte over its limit. `checkpoint` refused an
existing file, link, dangling link and directory before it used the database, and changed
none of them. An output directory that is a link was refused. The MCP server, worker,
health and service modules do not load this code. The probe did not cover a restore root
whose parent is a link.

Disposition: false positives relative to the operator boundary, recorded on each alert. The
owner approved the dismissals. The review does not show that every ancestor directory is
safe: those stay the operator's, as in the [first triage](codeql-triage-2026-10-18.md).
Reassess if a service or a remote client can choose one of these paths.

No query, path or gate was excluded.

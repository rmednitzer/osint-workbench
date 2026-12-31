"""Fail closed on unclassified public files, URLs and common secret patterns.

This is a backstop, not an anonymity or exhaustive secret-detection guarantee.
Private exact values can be supplied in a JSON array outside the repository.
Local preflight also inspects the index and new paths, with redacted locations.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from contextlib import contextmanager, nullcontext
from itertools import islice
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
ALLOWED_ROOTS = {
    "src",
    "tests",
    "scripts",
    "docs",
    "config",
    ".github",
}
ALLOWED_FILES = {
    ".gitignore",
    ".dockerignore",
    "pyproject.toml",
    "uv.lock",
    "build-constraints.txt",
    "LICENSE",
    "README.md",
    "STATUS.md",
    "ROADMAP.md",
    "AGENTS.md",
    "CLAUDE.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "renovate.json",
    # Reviewed opt-in container profile; private build inputs remain external.
    "containers/core/Dockerfile",
    "containers/core/compose.json",
    "containers/core/entrypoint.py",
    "containers/core/bootstrap.py",
    "containers/core/acceptance.py",
}
DOCUMENTATION_HOSTS = {
    "github.com",
    "raw.githubusercontent.com",
    "modelcontextprotocol.io",
    "py.sdk.modelcontextprotocol.io",
    "pypi.org",
    "www.postgresql.org",
    "www.rfc-editor.org",
    "docs.python.org",
    "www.encode.io",
    "www.psycopg.org",
    "csrc.nist.gov",
    "psas.scripts.mit.edu",
    "owasp.org",
    "genai.owasp.org",
    "www.apache.org",
    "onnxruntime.ai",
    "docs.ollama.com",
    "docs.vllm.ai",
    "huggingface.co",
    "apache.org",
    "man7.org",
    "docs.github.com",
    "docs.docker.com",
    "docs.renovatebot.com",
    "code.claude.com",
    "developers.openai.com",
}
REGISTRY_HOSTS = {"pypi.org", "files.pythonhosted.org"}
URLS = re.compile(r'https?://[^\s"\x27<>),]+', re.IGNORECASE)
# Try each maximal local part once, including adjacent addresses. Repeated
# suffix searches on a long identifier without an @ can take quadratic time.
EMAILS = re.compile(r"(?<![A-Za-z0-9._%+-])(?=([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}))")
_METADATA_LOCAL = r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~\[\]-]"
METADATA_EMAILS = re.compile(rf"{_METADATA_LOCAL}+@[A-Za-z0-9.-]+")
_METADATA_CANDIDATES = re.compile(rf"(?<!{_METADATA_LOCAL})(?=({METADATA_EMAILS.pattern}))")
SECRETS = [
    re.compile(
        r"-----BEGIN (?:PGP PRIVATE KEY BLOCK|"
        r"(?:(?:RSA|EC|OPENSSH|ENCRYPTED|DSA) )?PRIVATE KEY)-----"
    ),
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{82}"),
    # Stateless installation tokens have an app ID and three base64url segments.
    re.compile(r"\bghs_[0-9]+_[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
]
MAX_NEW_COMMITS = 1000
MAX_COMMIT_BYTES = 256 * 1024
MAX_METADATA_BYTES = 16 * 1024 * 1024
MAX_PRIVATE_POLICY_BYTES = 1024 * 1024
MAX_SOURCE_FILES = 10000
MAX_SOURCE_BYTES = 8 * 1024 * 1024
MAX_SOURCE_TOTAL = 64 * 1024 * 1024
MAX_SOURCE_INVENTORY = 4 * 1024 * 1024
AUTOMATION_NAME = "Automated Contributor"
AUTOMATION_EMAIL = "automation@example.invalid"
# Exact public identities. No address is approved just because it appeared in history.
OWNER_NOREPLY = "2254290+rmednitzer@users.noreply.github.com"
RENOVATE_NOREPLY = "29139614+renovate[bot]@users.noreply.github.com"
AUTHOR_EMAILS = frozenset({AUTOMATION_EMAIL, OWNER_NOREPLY, RENOVATE_NOREPLY})
COMMITTER_EMAILS = AUTHOR_EMAILS | {"noreply@github.com"}


class MetadataError(Exception):
    """Fixed public disposition; never include Git diagnostics or revision input."""


def _git(root, arguments, *, limit=MAX_COMMIT_BYTES, data=None):
    # A relative PATH entry would resolve against the repository passed as cwd.
    # Only use the operator's absolute program directories, including in Git.
    search_path = os.pathsep.join(p for p in os.get_exec_path() if os.path.isabs(p))
    git = shutil.which("git", path=search_path)
    if not git or not os.path.isabs(git):
        raise MetadataError("metadata-git-unavailable")
    with tempfile.TemporaryFile() as output:
        try:
            # Use the resolved Git with separate arguments and no shell.
            result = subprocess.run(  # noqa: S603
                [
                    git,
                    "--no-replace-objects",
                    "--no-pager",
                    "-c",
                    "core.fsmonitor=false",
                    *arguments,
                ],
                cwd=root,
                input=data,
                stdout=output,
                stderr=subprocess.DEVNULL,
                env={
                    **os.environ,
                    "PATH": search_path,
                    "GIT_NO_LAZY_FETCH": "1",
                    "GIT_ALLOW_PROTOCOL": "",
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_OPTIONAL_LOCKS": "0",
                },
                timeout=10,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise MetadataError("metadata-git-unavailable") from None
        if result.returncode:
            raise MetadataError("metadata-revision-unavailable")
        output.seek(0)
        value = output.read(limit + 1)
    if len(value) > limit:
        raise MetadataError("metadata-limit-exceeded")
    return value


def _revision(root, revision):
    value = _git(root, ["rev-parse", "--verify", "--end-of-options", revision + "^{commit}"])
    if not re.fullmatch(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})\n", value):
        raise MetadataError("metadata-revision-unavailable")
    return value.decode().strip()


def _commit(root, revision):
    size = _git(root, ["cat-file", "-s", revision], limit=32)
    if not re.fullmatch(rb"[0-9]+\n", size):
        raise MetadataError("metadata-invalid-commit")
    if int(size) > MAX_COMMIT_BYTES:
        raise MetadataError("metadata-limit-exceeded")
    raw = _git(root, ["cat-file", "commit", revision], limit=MAX_COMMIT_BYTES)
    try:
        if b"\0" in raw:
            raise ValueError
        text = raw.decode("utf-8")
        headers, _ = text.split("\n\n", 1)
        emails = []
        for label in ("author", "committer"):
            rows = [line for line in headers.splitlines() if line.startswith(label + " ")]
            if len(rows) != 1:
                raise ValueError
            match = re.fullmatch(r"\w+ [^<>\n]* <([^<>\n]*)> -?[0-9]+ [+-][0-9]{4}", rows[0])
            if match is None:
                raise ValueError
            emails.append(match[1])
    except (UnicodeError, ValueError):
        raise MetadataError("metadata-invalid-commit") from None
    return text, emails, len(raw)


def _metadata_categories(text, private_values, *, allowed=AUTHOR_EMAILS, reviewed_span=None):
    categories = set(inspect_text("docs/commit-metadata", text, private_values)) - {"email"}
    if any(
        m[1] not in allowed and m.span(1) != reviewed_span
        for m in _METADATA_CANDIDATES.finditer(text)
    ):
        categories.add("metadata-email")
    return sorted(categories)


def scan_message_file(path, private_values=()):
    """Preflight an exact planned public message without creating a Git object.

    Final-component guard only; callers protect parents and custody through use.
    Use only the approved public identities in optional trailers.
    Diagnostics never reproduce the selected path or message.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_COMMIT_BYTES:
                raise ValueError
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                raw = stream.read(MAX_COMMIT_BYTES + 1)
        finally:
            os.close(descriptor)
        if len(raw) > MAX_COMMIT_BYTES or b"\0" in raw:
            raise ValueError
        categories = _metadata_categories(raw.decode("utf-8"), private_values)
    except (OSError, ValueError):
        categories = ["message-input-refused"]
    return [{"path": "<planned-message>", "category": category} for category in categories]


def scan_pr_event(path, private_values=()):
    """Scan the text and retain the same event for the optional test-merge check."""
    try:
        raw = _working_bytes(path.parent, path.name, MAX_SOURCE_INVENTORY)
        event = json.loads(raw)
        pr = event["pull_request"]
        title, body = pr["title"], pr["body"]
        if (
            not isinstance(title, str)
            or not title
            or (body is not None and not isinstance(body, str))
        ):
            raise ValueError
        text = title + "\n\n" + (body or "")
        if "\0" in text or len(text.encode()) > MAX_COMMIT_BYTES:
            raise ValueError
        # Links in upstream release notes are not copied into a blank merge body.
        categories = set(_metadata_categories(text, private_values)) - {"unclassified-url"}
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        event, categories = None, {"pr-event-refused"}
    findings = [{"path": "<pr-text>", "category": category} for category in sorted(categories)]
    if findings or os.environ.get("GITHUB_EVENT_PATH") != str(path):
        return findings, None
    return findings, event


def _reviewed_test_head(event, base, revision):
    """Only an owner body edit on the exact Actions PR merge ref can record review."""
    env = os.environ
    if (
        event is None
        or env.get("GITHUB_ACTIONS") != "true"
        or env.get("GITHUB_EVENT_NAME") != "pull_request"
        or env.get("GITHUB_SHA") != revision
    ):
        return None
    try:
        repo, pr = event["repository"], event["pull_request"]
        owner, number = repo["owner"]["id"], pr["number"]
        head = pr["head"]["sha"]
        digest = hashlib.sha256(f"{repo['id']}:{number}:{revision}".encode()).hexdigest()
        receipt = f"Reviewed GitHub test merge `sha256:{digest}`"
        before = event["changes"]["body"]["from"].replace("\r\n", "\n").rstrip()
        if (
            event["action"] == "edited"
            and repo["id"] == pr["base"]["repo"]["id"] == pr["head"]["repo"]["id"]
            and str(repo["id"]) == env.get("GITHUB_REPOSITORY_ID")
            and owner == event["sender"]["id"] == pr["user"]["id"] == 2254290
            and str(owner) == env.get("GITHUB_ACTOR_ID") == env.get("GITHUB_REPOSITORY_OWNER_ID")
            and env.get("GITHUB_REF") == f"refs/pull/{number}/merge"
            and pr["base"]["sha"] == base
            and re.fullmatch("[0-9a-f]{40}", head)
            and receipt not in before
            and pr["body"].replace("\r\n", "\n").rstrip() == before + "\n\n" + receipt
        ):
            return head
    except (KeyError, TypeError, AttributeError):
        pass
    return None


def _test_author_span(root, headers, body, base, head):
    """Only the author address of the reviewed, content-preserving merge is in scope."""
    if not head or body.rstrip("\n") != f"Merge {head} into {base}":
        return None
    tree = _git(root, ["rev-parse", "--verify", f"{head}^{{tree}}"]).decode().strip()
    match = re.match(
        rf"tree {tree}\nparent {base}\nparent {head}\n"
        rf"author [^<>\n]* <({_METADATA_LOCAL}+@[A-Za-z0-9.-]+)> [0-9]+ [+-][0-9]{{4}}\n"
        r"committer GitHub <noreply@github\.com> [0-9]+ [+-][0-9]{4}(?:\n|$)",
        headers,
    )
    if match and match[1] not in COMMITTER_EMAILS and headers.count("\nparent ") == 2:
        return match.span(1)
    return None


def _scan_revisions(root, revisions, private_values, *, test_merge=None):
    if len(revisions) > MAX_NEW_COMMITS:
        raise MetadataError("metadata-limit-exceeded")
    findings, total = [], 0
    for revision in revisions:
        text, (author, committer), size = _commit(root, revision)
        total += size
        if total > MAX_METADATA_BYTES:
            raise MetadataError("metadata-limit-exceeded")
        headers, body = text.split("\n\n", 1)
        span = None
        if test_merge and revision == test_merge[0]:
            span = _test_author_span(root, headers, body, *test_merge[1:])
        categories = set(
            _metadata_categories(
                headers, private_values, allowed=COMMITTER_EMAILS, reviewed_span=span
            )
        )
        categories.update(_metadata_categories(body, private_values))
        if (author not in AUTHOR_EMAILS and span is None) or committer not in COMMITTER_EMAILS:
            categories.add("metadata-email")
        findings.extend({"commit": revision, "category": c} for c in sorted(categories))
    return findings


def scan_commit_metadata(root, base_revision, private_values=(), *, pr_event=None):
    """Scan every commit in base..HEAD. The reviewed base grants no identities."""
    try:
        base, head = _revision(root, base_revision), _revision(root, "HEAD")
        _git(root, ["merge-base", "--is-ancestor", base, head])
        revisions = (
            _git(root, ["rev-list", f"--max-count={MAX_NEW_COMMITS + 1}", base + ".." + head])
            .decode()
            .splitlines()
        )
        reviewed = _reviewed_test_head(pr_event, base, head)
        findings = _scan_revisions(
            root, revisions, private_values, test_merge=(head, base, reviewed) if reviewed else None
        )
        return {"scanned_commits": len(revisions), "findings": findings}
    except MetadataError as exc:
        return {"scanned_commits": 0, "findings": [{"category": str(exc)}]}


def inspect_text(name: str, content: str, private_values=(), *, verified_notice=False) -> list[str]:
    findings = []
    if private_values:
        folded = content.casefold()
        if any(value and value.casefold() in folded for value in private_values):
            findings.append("private-identifier")
    if any(pattern.search(content) for pattern in SECRETS):
        findings.append("credential-pattern")
    domain_text = content
    if name == ".gitignore":
        domain_text = "\n".join(
            line
            for line in content.splitlines()
            if line not in {"CLAUDE." + "local.md", ".claude/settings." + "local.json"}
        )
    if re.search(r"(?<![\w.-])[\w.-]+\.(?:internal|lan|local)\b", domain_text, re.IGNORECASE):
        findings.append("internal-domain")
    # Also check a local part and domain joined across Python string literals.
    email_text = content
    if name.endswith(".py") and "@" in content:
        email_text = re.sub(r"""(?<=[\w.%+-])["']\s*(?:\+\s*)?["'](?=@)""", "", content)
    for email in EMAILS.findall(email_text) if "@" in email_text else ():
        if (
            email not in COMMITTER_EMAILS
            and not email.endswith((".invalid", "@noreply.github.com"))
            and not (name.startswith("tests/") and email.endswith(".example"))
        ):
            findings.append("email")
    for url in URLS.findall(content):
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
        except ValueError:
            findings.append("invalid-url")
            continue
        allowed = (
            (
                verified_notice
                and name == "missing-wheel-notices.txt"
                and url
                in {
                    "http:" + "//www.apache.org/licenses/",
                    "http:" + "//www.apache.org/licenses/LICENSE-2.0",
                }
            )
            or (
                name == "renovate.json"
                and url == "https:" + "//docs.renovatebot.com/renovate-schema.json"
            )
            or (
                name == "scripts/prepare_encoder.py"
                and host == "huggingface.co"
                and parts.path == "/"
            )
            or (
                name == "scripts/prepare_native.py"
                and host == "codeload.github.com"
                and parts.path == "/ggml-org/llama.cpp/tar.gz/"
            )
            or (
                name == "docs/local-inference-api.md"
                and url == "http:" + "//127.0.0.1:11434/v1/chat/completions"
            )
            or (
                name == "scripts/test_reference_deployment.py"
                and url == "http:" + "//127.0.0.1:{peer.server_port}/v1/chat/completions"
            )
            or host.endswith(".invalid")
            or (
                name == ".github/workflows/compose-core.yml"
                and url == "https:" + "//pypi.org/simple"
            )
            or (name == "uv.lock" and host in REGISTRY_HOSTS)
            or (name == "pyproject.toml" and host == "pypi.org" and parts.path == "/simple")
            or (
                (name.startswith("docs/") or Path(name).name == "LICENSE")
                and host in DOCUMENTATION_HOSTS
            )
            or (
                name.startswith("tests/")
                and url
                in {
                    "https:" + "//unapproved.example/feed",
                    "https:" + "//github.com/example/repo",
                    "https:" + "//pypi.org/simple",
                }
            )
        )
        synthetic_auth = name.startswith("tests/") and host.endswith(".invalid")
        if ((parts.username or parts.password) and not synthetic_auth) or not allowed:
            findings.append("unclassified-url")
    return sorted(set(findings))


def selected_files():
    data = _git(ROOT, ["ls-files", "-z"], limit=MAX_SOURCE_INVENTORY)
    return [name for name in data.decode().split("\0") if name]


def _local_inventory(root):
    """Keep the original NUL records. Never ask Git to run a content filter."""

    def listing(*options):
        return _git(root, ["ls-files", "-z", *options], limit=MAX_SOURCE_INVENTORY)

    if listing("--cached", "--ignored", "--exclude-standard"):
        raise ValueError
    return listing("--stage"), listing("--others", "--exclude-standard")


def _index_blobs(root, oids):
    """Check all sizes before requesting bytes. Verify framing and object order."""
    if not oids:
        return
    request = b"".join(oid + b"\n" for oid in oids)
    headers = _git(root, ["cat-file", "--batch-check"], data=request, limit=MAX_SOURCE_INVENTORY)
    sizes = []
    for oid, header in zip(oids, headers.splitlines(), strict=True):
        actual, kind, size = header.split(b" ")
        if actual != oid or kind != b"blob" or not size.isdigit() or int(size) > MAX_SOURCE_BYTES:
            raise ValueError
        sizes.append(int(size))
    if sum(sizes) > MAX_SOURCE_TOTAL:
        raise ValueError
    expected = len(headers) + sum(sizes) + len(oids)
    data = _git(root, ["cat-file", "--batch"], data=request, limit=expected)
    if len(data) != expected:
        raise ValueError
    position = 0
    for header, size in zip(headers.splitlines(keepends=True), sizes, strict=True):
        start = position + len(header)
        end = start + size
        if data[position:start] != header or data[end : end + 1] != b"\n":
            raise ValueError
        yield data[start:end]
        position = end + 1


_READ_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


@contextmanager
def _directory(path):
    """Open one component at a time, including ancestors of an external build."""
    if path.anchor not in {"", "/"} or ".." in path.parts:
        raise ValueError
    flags = _READ_FLAGS | os.O_DIRECTORY
    directory = os.open("/" if path.is_absolute() else ".", flags)
    try:
        for part in path.parts[1:] if path.is_absolute() else path.parts:
            name = os.path.basename(part)
            if name != part or name in {"", ".", ".."}:
                raise ValueError
            child = os.open(name, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        yield directory
    finally:
        os.close(directory)


@contextmanager
def _regular_file(directory, name, maximum):
    """Bind bounded reads to a regular file and check identity on both sides."""
    if name != os.path.basename(name) or name in {"", ".", ".."}:
        raise ValueError
    before = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode) or before.st_size > maximum:
        raise ValueError
    fd = os.open(name, _READ_FLAGS, dir_fd=directory)
    try:
        opened = os.fstat(fd)
        if (
            not stat.S_ISREG(opened.st_mode)
            or not os.path.samestat(before, opened)
            or before.st_ctime_ns != opened.st_ctime_ns
            or before.st_size != opened.st_size
        ):
            raise ValueError
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream, opened.st_size
        after = os.fstat(fd)
        current = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if (
            after.st_size != opened.st_size
            or after.st_ctime_ns != opened.st_ctime_ns
            or not os.path.samestat(after, current)
        ):
            raise ValueError
    finally:
        os.close(fd)


def _working_bytes(root, name, maximum):
    path = root / name
    with _directory(path.parent) as directory:
        with _regular_file(directory, path.name, maximum) as (stream, size):
            data = stream.read(maximum + 1)
            if len(data) != size:
                raise ValueError
            return data


def scan_local_sources(root, private_values=()):
    """Inspect proposed Git blobs and working bytes, without printing paths."""
    findings = []

    def inspect(scope, position, name, data):
        if b"\0" in data:
            raise ValueError
        categories = inspect_text("<filename>", name, private_values)
        categories += inspect_text(name, data.decode("utf-8"), private_values)
        for category in sorted(set(categories)):
            findings.append({"path": scope, "position": position, "category": category})

    try:
        index, others = _local_inventory(root)
        names, oids = [], []
        if index.count(b"\0") + others.count(b"\0") > MAX_SOURCE_FILES:
            raise ValueError
        if (index and not index.endswith(b"\0")) or (others and not others.endswith(b"\0")):
            raise ValueError
        for record in index.split(b"\0")[:-1]:
            header, name = record.split(b"\t", 1)
            mode, oid, stage = header.split(b" ")
            if mode not in (b"100644", b"100755") or stage != b"0":
                raise ValueError
            if not re.fullmatch(rb"(?:[0-9a-f]{40}|[0-9a-f]{64})", oid):
                raise ValueError
            names.append(name.decode("utf-8"))
            oids.append(oid)
        new = others.decode("utf-8").split("\0")[:-1]
        if len(set(names + new)) != len(names) + len(new):
            raise ValueError
        for name in names + new:
            parts = name.split("/")
            if (
                any(part in {"", ".", ".."} for part in parts)
                or "\\" in name
                or not name.isprintable()
                or (parts[0] not in ALLOWED_ROOTS and name not in ALLOWED_FILES)
            ):
                raise ValueError
        for i, data in enumerate(_index_blobs(root, oids), start=1):
            inspect("<index>", i, names[i - 1], data)
        remaining = MAX_SOURCE_TOTAL
        for scope, paths in (("<worktree>", names), ("<untracked>", new)):
            for i, name in enumerate(paths, start=1):
                data = _working_bytes(root, name, min(remaining, MAX_SOURCE_BYTES))
                remaining -= len(data)
                inspect(scope, i, name, data)
        if (index, others) != _local_inventory(root):
            raise ValueError
    except (MetadataError, OSError, ValueError):
        return {"scanned_files": None, "findings": [{"category": "local-input-refused"}]}
    return {
        "scanned_files": len(names) + len(new),
        "scanned_index_files": len(oids),
        "scanned_untracked_files": len(new),
        "findings": findings,
    }


def scan_generated_evidence(directory, private_values=()):
    """Scan exact generated sets; notice URLs require byte-exact upstream proof."""
    from build_evidence import EvidenceError, read_regular
    from build_notices import NoticeError, bundle

    assurance = {
        "sbom.cdx.json",
        "licence-review.json",
        "native-review.json",
        "missing-wheel-notices.txt",
    }
    receipts = {"manifest.json", "manifest.sha256"}
    findings = []
    try:
        names = {path.name for path in directory.iterdir()}
        if names not in (assurance, receipts):
            return [{"path": "<generated-evidence>", "category": "invalid-evidence-set"}]
        for name in sorted(names):
            _, _, data = read_regular(directory / name, 4 * 1024 * 1024, collect=True)
            verified_notice = False
            if name == "missing-wheel-notices.txt":
                _, _, policy = read_regular(
                    ROOT / "docs/security/dependency-licences.json", 4 * 1024 * 1024, collect=True
                )
                if data == bundle(policy, root=ROOT):
                    verified_notice = True
                else:
                    findings.append({"path": name, "category": "notice-provenance-mismatch"})
            findings.extend(
                {"path": name, "category": category}
                for category in inspect_text(
                    name, data.decode("utf-8"), private_values, verified_notice=verified_notice
                )
            )
    except (EvidenceError, NoticeError, OSError, ValueError):
        findings.append({"path": "<generated-evidence>", "category": "evidence-input-refused"})
    return findings


MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 10000


def scan_archive(artifact, private_values=(), *, directory_fd=None):
    """Scan physical members and exposed text metadata; refuse ambiguity.

    This checks supported wheel/sdist representations, not arbitrary binary
    containers or arbitrary secret encodings. Unsupported ZIP extras fail closed.
    """
    findings: list[dict[str, str]] = []
    seen: set[str] = set()
    total = 0

    def report(category):
        findings.append({"path": "<artifact>", "category": category})

    def inspect(name, data):
        nonlocal total
        total += len(data)
        if total > MAX_ARCHIVE_BYTES:
            raise ValueError
        text = data.decode("utf-8") if isinstance(data, bytes) else data
        for category in inspect_text(name, text, private_values):
            report(category)

    def member_name(name):
        # One spelling per path. Do not let directory aliases mask a file.
        key = name.removesuffix("/")
        if (
            not key
            or key in seen
            or len(seen) >= MAX_ARCHIVE_MEMBERS
            or "\\" in key
            or any(ord(c) < 32 for c in key)
            or key.startswith("/")
            or any(p in {"", ".", ".."} for p in key.split("/"))
        ):
            raise ValueError
        seen.add(key)
        inspect("<archive-metadata>", name)
        return name.split("/", 1)[-1] if artifact.name.endswith(".tar.gz") else name

    def inspect_archive(source):
        inspect("<archive-metadata>", artifact.name)
        if artifact.suffix == ".whl":
            with zipfile.ZipFile(source) as archive:
                inspect("<archive-metadata>", archive.comment)
                for info in archive.infolist():
                    relative = member_name(info.filename)
                    inspect("<archive-metadata>", info.comment)
                    kind = stat.S_IFMT(info.external_attr >> 16)
                    if info.extra or kind not in {0, stat.S_IFREG, stat.S_IFDIR}:
                        raise ValueError
                    if info.is_dir():
                        if info.file_size or kind == stat.S_IFREG:
                            raise ValueError
                        continue
                    if kind == stat.S_IFDIR or info.file_size > MAX_ARCHIVE_BYTES - total:
                        raise ValueError
                    with archive.open(info) as stream:
                        inspect(relative, stream.read(MAX_ARCHIVE_BYTES - total + 1))
        elif artifact.name.endswith(".tar.gz"):
            with tarfile.open(fileobj=source) as tar:
                for member in tar:
                    relative = member_name(member.name)
                    for value in (member.uname, member.gname, member.linkname):
                        inspect("<archive-metadata>", value)
                    for key, value in member.pax_headers.items():
                        inspect("<archive-metadata>", key)
                        inspect("<archive-metadata>", value)
                    if member.isdir():
                        if member.size:
                            raise ValueError
                    elif member.isfile() and not member.issparse():
                        if member.size > MAX_ARCHIVE_BYTES - total:
                            raise ValueError
                        extracted = tar.extractfile(member)
                        if extracted is None:
                            raise ValueError
                        with extracted:
                            inspect(relative, extracted.read(MAX_ARCHIVE_BYTES - total + 1))
                    else:
                        raise ValueError
                for key, value in tar.pax_headers.items():
                    inspect("<archive-metadata>", key)
                    inspect("<archive-metadata>", value)
        else:
            report("unknown-artifact")

    try:
        parent = _directory(artifact.parent) if directory_fd is None else nullcontext(directory_fd)
        with parent as directory:
            with _regular_file(directory, artifact.name, MAX_ARCHIVE_BYTES) as (source, _):
                inspect_archive(source)
    except (
        OSError,
        ValueError,
        UnicodeError,
        tarfile.TarError,
        zipfile.BadZipFile,
        RuntimeError,
        NotImplementedError,
    ):
        report("archive-input-refused")
    return findings


def scan_artifacts(directory, private_values=()):
    findings = []
    try:
        with _directory(directory) as fd:
            before = os.fstat(fd)
            with os.scandir(fd) as entries:
                names = sorted(entry.name for entry in islice(entries, MAX_ARCHIVE_MEMBERS + 1))
            if not names or names == [".gitignore"] or len(names) > MAX_ARCHIVE_MEMBERS:
                raise ValueError
            for name in names:
                if name == ".gitignore":
                    with _regular_file(fd, ".gitignore", 1) as (marker, _):
                        if marker.read(2) != b"*":
                            raise ValueError
                else:
                    findings.extend(scan_archive(Path(name), private_values, directory_fd=fd))
            with _directory(directory) as current:
                after = os.fstat(current)
                if not os.path.samestat(before, after) or before.st_ctime_ns != after.st_ctime_ns:
                    raise ValueError
    except (OSError, ValueError):
        findings.append({"path": "<artifact>", "category": "artifact-input-refused"})
    return findings


def scan_tracked_sources(private_values):
    findings = []
    try:
        files = selected_files()
    except (MetadataError, OSError, UnicodeError):
        return {"scanned_files": None, "findings": [{"category": "source-inventory-refused"}]}
    for name in files:
        path = ROOT / name
        if (
            name.split("/")[0] not in ALLOWED_ROOTS and name not in ALLOWED_FILES
        ) or path.is_symlink():
            findings.append({"path": name, "category": "unselected-path"})
            continue
        try:
            content = path.read_text()
        except (UnicodeError, OSError):
            findings.append({"path": name, "category": "unreviewed-binary-or-missing"})
            continue
        findings.extend(
            {"path": name, "category": c} for c in inspect_text(name, content, private_values)
        )
    return {"scanned_files": len(files), "findings": findings}


def read_private_policy():
    private_file = os.environ.get("OW_PRIVATE_DENYLIST")
    try:
        if private_file:
            fd = os.open(private_file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PRIVATE_POLICY_BYTES:
                    raise ValueError
                with os.fdopen(fd, "rb", closefd=False) as stream:
                    raw = stream.read(MAX_PRIVATE_POLICY_BYTES + 1)
            finally:
                os.close(fd)
            if len(raw) > MAX_PRIVATE_POLICY_BYTES:
                raise ValueError
            values = json.loads(raw.decode("utf-8"))
        else:
            values = []
        if (
            not isinstance(values, list)
            or len(values) > 10000
            or any(not isinstance(v, str) or len(v) > 4096 for v in values)
        ):
            raise ValueError
        return values
    except (OSError, ValueError, UnicodeError, RecursionError):
        raise ValueError("invalid-private-policy") from None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--local",
        dest="local_preflight",
        action="store_true",
        help="Check index blobs, worktree and nonignored new files with redacted locations",
    )
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--evidence", type=Path, action="append", default=[])
    parser.add_argument("--base-revision", help="Explicit reviewed ancestor; scan only base..HEAD")
    parser.add_argument("--pr-event", type=Path, help="Check GitHub PR title and body for email")
    parser.add_argument(
        "--allow-base-identities",
        action="store_true",
        help="Compatibility only. Base identities cannot extend the approved list.",
    )
    parser.add_argument(
        "--message-file", type=Path, help="Preflight an exact planned public message"
    )
    args = parser.parse_args()
    if args.allow_base_identities and args.base_revision is None:
        parser.error("--allow-base-identities requires --base-revision")
    try:
        values = read_private_policy()
    except ValueError:
        print(json.dumps({"findings": [{"category": "invalid-private-policy"}]}))
        return 1
    source = (
        scan_local_sources(ROOT, values) if args.local_preflight else scan_tracked_sources(values)
    )
    findings = source["findings"]
    if args.artifacts:
        findings.extend(scan_artifacts(args.artifacts, values))
    for directory in args.evidence:
        findings.extend(scan_generated_evidence(directory, values))
    if args.message_file is not None:
        findings.extend(scan_message_file(args.message_file, values))
    event = None
    if args.pr_event is not None:
        pr_findings, event = scan_pr_event(args.pr_event, values)
        findings.extend(pr_findings)
    metadata = (
        scan_commit_metadata(ROOT, args.base_revision, values, pr_event=event)
        if args.base_revision is not None
        else {"scanned_commits": None, "findings": []}
    )
    findings.extend(metadata["findings"])
    print(
        json.dumps(
            {**source, "scanned_commits": metadata["scanned_commits"]},
            sort_keys=True,
        )
    )
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())

"""Install a reviewed, clone-local Git identity and pre-publication checks."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

# With -I, import only the reviewed sibling, never modules from a checked-out branch.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_publication as policy  # noqa: E402

STAGES = ("prepare-commit-msg", "commit-msg", "pre-push")
SNAPSHOT = "ow-publication"
OBJECT_ID = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
MAX_REF_BYTES = 16 * 1024
MAX_REFS = 100


def require(ok):
    if not ok:
        raise ValueError


def github(*args):
    """Explicit owner preflight only. Never print account data or authentication errors."""
    result = subprocess.run(
        ["gh", "api", "--hostname", "github.com", "-H", "Cache-Control: no-cache", *args],
        capture_output=True,
        timeout=20,
        check=False,
        env={**os.environ, "GH_DEBUG": "", "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
    )
    require(result.returncode == 0)
    return json.loads(result.stdout)


def check_web():
    response = github(
        "graphql",
        "-f",
        "query=query { viewer { login databaseId email } "
        'repository(owner:"rmednitzer",name:"osint-workbench") { '
        "owner { login } viewerDefaultCommitEmail viewerPossibleCommitEmails } }",
    )
    require(not response.get("errors"))
    viewer, repository = response["data"]["viewer"], response["data"]["repository"]
    alias = f"{viewer['databaseId']}+{viewer['login']}@users.noreply.github.com"
    require(alias == policy.OWNER_NOREPLY and repository["owner"]["login"] == viewer["login"])
    require(not viewer["email"])
    require(repository["viewerPossibleCommitEmails"] == [alias])
    require(repository["viewerDefaultCommitEmail"] == alias)
    emails = github("user/emails?per_page=100")
    [primary] = [entry for entry in emails if entry["primary"]]
    require(primary["visibility"] == "private" and primary["verified"] is True)
    require(not any(entry["visibility"] == "public" for entry in emails))
    require(github("user/public_emails?per_page=100") == [])


def git(*args, **kwargs):
    return policy._git(Path.cwd(), list(args), **kwargs)


def check_identity(values):
    for role, allowed in (
        ("AUTHOR", policy.AUTHOR_EMAILS),
        ("COMMITTER", policy.COMMITTER_EMAILS),
    ):
        ident = git("var", f"GIT_{role}_IDENT").decode()
        match = re.fullmatch(r"[^<>\n]* <([^<>\n]*)> -?[0-9]+ [+-][0-9]{4}\n", ident)
        require(match and match[1] in allowed)
        require(not policy._metadata_categories(ident, values, allowed=allowed))


def check_files(revisions, values):
    """Inspect new blob versions, including intermediate and merged changes."""
    if not revisions:
        return
    records = git(
        "diff-tree",
        "--stdin",
        "--root",
        "-r",
        "-m",
        "--diff-filter=AMT",
        "--no-abbrev",
        "--no-renames",
        "--no-commit-id",
        "--no-ext-diff",
        "-z",
        data=("\n".join(revisions) + "\n").encode(),
        limit=policy.MAX_SOURCE_INVENTORY,
    ).split(b"\0")
    require(records.pop() == b"" and len(records) % 2 == 0)
    entries = {}
    for header, path in zip(records[::2], records[1::2], strict=True):
        _, mode, _, oid, status = header.split(b" ")
        require(mode in (b"100644", b"100755") and status in (b"A", b"M", b"T"))
        require(OBJECT_ID.fullmatch(oid.decode("ascii")))
        entries[oid, path.decode()] = None
    require(len(entries) <= policy.MAX_SOURCE_FILES)
    blobs = policy._index_blobs(Path.cwd(), [oid for oid, _ in entries])
    for (_, name), data in zip(entries, blobs, strict=True):
        require(b"\0" not in data and not policy.inspect_text("<filename>", name, values))
        require(not policy.inspect_text(name, data.decode(), values))


def commit_tip(oid, values):
    kind = git("cat-file", "-t", oid)
    if kind == b"tag\n":
        text = git("cat-file", "tag", oid).decode()
        require("\0" not in text and not policy._metadata_categories(text, values))
        headers, _ = text.split("\n\n", 1)
        fields = headers.splitlines()
        require(fields[0].startswith("object ") and fields[1] == "type commit")
        oid = fields[0].removeprefix("object ")
        require(OBJECT_ID.fullmatch(oid))
        [tagger] = [line for line in fields if line.startswith("tagger ")]
        match = re.fullmatch(r"tagger [^<>\n]* <([^<>\n]*)> -?[0-9]+ [+-][0-9]{4}", tagger)
        require(match and match[1] in policy.AUTHOR_EMAILS)
        kind = git("cat-file", "-t", oid)
    require(kind == b"commit\n")
    return oid


def check_push(stream, base, values):
    """Use actual push inputs. Never exclude a mutable tracking ref or an arbitrary old tip."""
    require(git("rev-parse", "--is-shallow-repository") == b"false\n")
    require(OBJECT_ID.fullmatch(base) and git("cat-file", "-t", base) == b"commit\n")
    tips = set()
    for _ in range(MAX_REFS + 1):
        line = stream.readline(MAX_REF_BYTES + 1)
        if not line:
            break
        require(line.endswith(b"\n") and len(line) <= MAX_REF_BYTES)
        source, new, dest, old = line[:-1].decode().split(" ")
        require(source and OBJECT_ID.fullmatch(new) and OBJECT_ID.fullmatch(old))
        require(len(new) == len(old) == len(base))
        if new == "0" * len(base):
            continue
        require(dest.startswith(("refs/heads/", "refs/tags/")))
        require(not policy._metadata_categories(dest, values))
        tips.add(commit_tip(new, values))
    else:
        raise ValueError
    if not tips:
        return
    revisions = (
        git(
            "rev-list", f"--max-count={policy.MAX_NEW_COMMITS + 1}", *sorted(tips), "^" + base, "--"
        )
        .decode()
        .splitlines()
    )
    require(not policy._scan_revisions(Path.cwd(), revisions, values))
    check_files(revisions, values)


def run_hook(stage, args):
    values = policy.read_private_policy()
    if stage == "pre-push":
        check_push(sys.stdin.buffer, (HERE / "base").read_text().strip(), values)
    elif stage in ("prepare-commit-msg", "commit-msg"):
        check_identity(values)
        if stage == "commit-msg":
            require(not policy.scan_message_file(Path(args[0]), values))
    else:
        raise ValueError


def hook_bytes(stage):
    python = shlex.quote(sys.executable)
    return (
        "#!/bin/sh\n"
        f'exec {python} -I -B "${{0%/*}}/{SNAPSHOT}/guard_commits.py" hook {stage} "$@"\n'
    ).encode()


def setup(install, base):
    """Refuse competing hooks and local overrides. Never touch the global Git configuration."""
    root = Path.cwd()
    require(Path(git("rev-parse", "--show-toplevel").decode().strip()) == root)
    require(git("rev-parse", "--is-shallow-repository") == b"false\n")
    require(git("config", "--get", "--default", "", "core.hooksPath") == b"\n")
    hooks = root / ".git/hooks"
    require(
        hooks.resolve() == hooks
        and Path(git("rev-parse", "--git-path", "hooks").decode().strip()).resolve() == hooks
    )
    require(OBJECT_ID.fullmatch(base) and git("cat-file", "-t", base) == b"commit\n")
    git("merge-base", "--is-ancestor", base, "HEAD")
    settings = {"user.name": policy.AUTOMATION_NAME, "user.email": policy.AUTOMATION_EMAIL}
    for key, value in settings.items():
        current = git("config", "--local", "--get", "--default", "", key).decode().rstrip("\n")
        require(current == value or (install and not current))
    for role in ("author", "committer"):
        for field in ("name", "email"):
            require(git("config", "--get", "--default", "", f"{role}.{field}") == b"\n")
    snapshot = hooks / SNAPSHOT
    require(not snapshot.is_symlink())
    files = {
        snapshot / f: (HERE / f).read_bytes() for f in ("guard_commits.py", "check_publication.py")
    }
    files[snapshot / "base"] = (base + "\n").encode()
    files.update({hooks / stage: hook_bytes(stage) for stage in STAGES})
    for path, data in files.items():
        require(not path.is_symlink())
        if path.exists() or not install:
            require(path.is_file() and path.read_bytes() == data)
            if path.parent == hooks:
                require(os.access(path, os.X_OK))
    if install:
        hooks.mkdir(mode=0o700, exist_ok=True)
        snapshot.mkdir(mode=0o700, exist_ok=True)
        for path, data in files.items():
            if not path.exists():
                with path.open("xb") as file:
                    file.write(data)
                path.chmod(0o700 if path.parent == hooks else 0o600)
        for key, value in settings.items():
            if git("config", "--local", "--get", "--default", "", key) != (value + "\n").encode():
                git("config", "--local", key, value)
    for role in ("AUTHOR", "COMMITTER"):
        ident = git("var", f"GIT_{role}_IDENT").decode().rsplit(" ", 2)[0]
        require(ident == f"{policy.AUTOMATION_NAME} <{policy.AUTOMATION_EMAIL}>")
    check_identity(policy.read_private_policy())


def main():
    os.umask(0o077)
    if sys.argv[1:] == ["check-web"]:
        try:
            check_web()
        except (
            OSError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            subprocess.TimeoutExpired,
        ):
            print("Web identity unverified. Do not open or merge the PR.", file=sys.stderr)
            return 1
        print("Owner privacy and the approved GitHub no-reply address are active.")
        return 0
    hook = sys.argv[1:2] == ["hook"]
    try:
        if hook:
            run_hook(sys.argv[2], sys.argv[3:])
        else:
            parser = argparse.ArgumentParser(
                description=__doc__, epilog="Use check-web for a read-only GitHub owner preflight."
            )
            parser.add_argument("action", choices=("install", "verify"))
            parser.add_argument("--base", required=True, help="Reviewed public commit ID")
            args = parser.parse_args()
            setup(args.action == "install", args.base)
            print("Local Git identity and privacy hooks verified.")
    except (OSError, ValueError, IndexError, policy.MetadataError):
        if hook:
            print(
                "Publication refused. Check identities, message and outgoing files.",
                file=sys.stderr,
            )
        else:
            print(
                "Cannot verify privacy setup. Check base, hooks and local overrides.",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

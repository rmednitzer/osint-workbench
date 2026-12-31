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


class SetupRefusal(ValueError):
    """A fixed setup disposition; never include input or exception text."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


class SetupParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default diagnostic echoes untrusted actions and arguments.
        raise SetupRefusal("setup-arguments")


def require(ok, refusal=None):
    if not ok:
        if refusal:
            raise SetupRefusal(refusal)
        raise ValueError


def check_web():
    """Report the owner's last commit identity without requesting account email settings."""
    query = (
        "query { viewer { login databaseId } "
        'repository(owner:"rmednitzer",name:"osint-workbench") { '
        "owner { login } viewerDefaultCommitEmail } }"
    )
    # The operator supplies gh on PATH. The host, query and argument list are fixed here.
    result = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "gh",
            "api",
            "--hostname",
            "github.com",
            "-H",
            "Cache-Control: no-cache",
            "graphql",
            "-f",
            "query=" + query,
        ],
        capture_output=True,
        timeout=20,
        check=False,
        env={**os.environ, "GH_DEBUG": "", "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
    )
    require(result.returncode == 0)
    response = json.loads(result.stdout)
    require(not response.get("errors"))
    viewer, repository = response["data"]["viewer"], response["data"]["repository"]
    alias = f"{viewer['databaseId']}+{viewer['login']}@users.noreply.github.com"
    require(alias == policy.OWNER_NOREPLY and repository["owner"]["login"] == viewer["login"])
    require(repository["viewerDefaultCommitEmail"] in (alias, policy.AUTOMATION_EMAIL))


def git(*args, **kwargs):
    return policy._git(Path.cwd(), list(args), **kwargs)


def check_identity(values, *, git_options=(), setup_prefix=None):
    identity_refusal = f"{setup_prefix}-effective-identity" if setup_prefix else None
    policy_refusal = f"{setup_prefix}-private-policy" if setup_prefix else None
    for role, allowed in (
        ("AUTHOR", policy.AUTHOR_EMAILS),
        ("COMMITTER", policy.COMMITTER_EMAILS),
    ):
        ident = git(*git_options, "var", f"GIT_{role}_IDENT").decode()
        match = re.fullmatch(r"[^<>\n]* <([^<>\n]*)> -?[0-9]+ [+-][0-9]{4}\n", ident)
        require(match and match[1] in allowed, identity_refusal)
        if setup_prefix:
            require(
                ident.rsplit(" ", 2)[0] == f"{policy.AUTOMATION_NAME} <{policy.AUTOMATION_EMAIL}>",
                identity_refusal,
            )
        require(not policy._metadata_categories(ident, values, allowed=allowed), policy_refusal)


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


def prospective_settings(settings):
    """Do not hide identity settings that survive the intended local writes."""
    # The unrelated marker makes an empty lookup succeed without conflating a
    # missing setting with an explicit empty command/worktree override.
    fields = git(
        "-c",
        "ow.setupProbe=true",
        "config",
        "--null",
        "--show-scope",
        "--get-regexp",
        r"^(user\.(name|email)|ow\.setupprobe)$",
    ).split(b"\0")
    require(fields.pop() == b"" and len(fields) % 2 == 0, "setup-identity-config")
    effective = {}
    for scope, entry in zip(fields[::2], fields[1::2], strict=True):
        key, separator, value = entry.partition(b"\n")
        require(
            scope in (b"system", b"global", b"local", b"worktree", b"command") and separator,
            "setup-identity-config",
        )
        if key in (b"user.name", b"user.email"):
            effective[key.decode()] = (scope, value)
    for key, (scope, value) in effective.items():
        require(
            scope not in (b"worktree", b"command") or value == settings[key].encode(),
            "setup-identity-override",
        )
    return tuple(part for key, value in settings.items() for part in ("-c", f"{key}={value}"))


def setup(install, base):
    """Preflight inputs before writes; I/O failures and races can leave partial setup."""
    phase = "setup-repository"
    try:
        root = Path.cwd()
        require(Path(git("rev-parse", "--show-toplevel").decode().strip()) == root, phase)
        phase = "setup-shallow"
        require(git("rev-parse", "--is-shallow-repository") == b"false\n", phase)
        phase = "setup-hooks-path"
        require(git("config", "--get", "--default", "", "core.hooksPath") == b"\n", phase)
        hooks = root / ".git/hooks"
        phase = "setup-hooks-location"
        require(
            not hooks.is_symlink()
            and hooks.resolve() == hooks
            and Path(git("rev-parse", "--git-path", "hooks").decode().strip()).resolve() == hooks,
            phase,
        )
        phase = "setup-base"
        require(OBJECT_ID.fullmatch(base) and git("cat-file", "-t", base) == b"commit\n", phase)
        git("merge-base", "--is-ancestor", base, "HEAD")
        settings = {"user.name": policy.AUTOMATION_NAME, "user.email": policy.AUTOMATION_EMAIL}
        phase = "setup-local-identity"
        for key, value in settings.items():
            current = git("config", "--local", "--get", "--default", "", key).decode().rstrip("\n")
            require(current == value or (install and not current), phase)
        phase = "setup-role-override"
        for role in ("author", "committer"):
            for field in ("name", "email"):
                require(git("config", "--get", "--default", "", f"{role}.{field}") == b"\n", phase)
        snapshot = hooks / SNAPSHOT
        require(not snapshot.is_symlink(), "setup-snapshot-link")
        phase = "setup-snapshot-input"
        files = {
            snapshot / f: (HERE / f).read_bytes()
            for f in ("guard_commits.py", "check_publication.py")
        }
        files[snapshot / "base"] = (base + "\n").encode()
        files.update({hooks / stage: hook_bytes(stage) for stage in STAGES})
        for path, data in files.items():
            require(not path.is_symlink(), "setup-hook-path")
            if path.exists() or not install:
                phase = "setup-hook-content"
                require(path.is_file() and path.read_bytes() == data, phase)
                if path.parent == hooks:
                    require(os.access(path, os.X_OK), "setup-hook-mode")
        phase = "setup-policy-input"
        values = policy.read_private_policy()
        phase = "setup-identity-config"
        options = prospective_settings(settings)
        phase = "setup-effective-identity"
        check_identity(values, git_options=options, setup_prefix="setup")
        if install:
            phase = "setup-write"
            hooks.mkdir(mode=0o700, exist_ok=True)
            snapshot.mkdir(mode=0o700, exist_ok=True)
            for path, data in files.items():
                if not path.exists():
                    with path.open("xb") as file:
                        file.write(data)
                    path.chmod(0o700 if path.parent == hooks else 0o600)
            for key, value in settings.items():
                if (
                    git("config", "--local", "--get", "--default", "", key)
                    != (value + "\n").encode()
                ):
                    git("config", "--local", key, value)
        phase = "setup-postflight-policy-input"
        values = policy.read_private_policy()
        phase = "setup-postflight-effective-identity"
        check_identity(values, setup_prefix="setup-postflight")
    except SetupRefusal:
        raise
    except (OSError, ValueError, RuntimeError, policy.MetadataError):
        # Python 3.12 Path.resolve() reports symlink loops as RuntimeError.
        raise SetupRefusal(phase) from None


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
            print("Could not confirm an approved last commit email for the owner.", file=sys.stderr)
            return 1
        print("The owner's last commit email reported by GitHub is approved.")
        return 0
    hook = sys.argv[1:2] == ["hook"]
    try:
        if hook:
            run_hook(sys.argv[2], sys.argv[3:])
        else:
            parser = SetupParser(
                description=__doc__, epilog="Optional: check-web reports the last GitHub identity."
            )
            parser.add_argument("action", choices=("install", "verify"))
            parser.add_argument("--base", required=True, help="Reviewed public commit ID")
            args = parser.parse_args()
            setup(args.action == "install", args.base)
            print("Local Git identity and privacy hooks verified.")
    except SetupRefusal as exc:
        print(f"Cannot verify privacy setup ({exc.code}).", file=sys.stderr)
        return 1
    except (OSError, ValueError, IndexError, policy.MetadataError):
        if hook:
            print(
                "Publication refused. Check identities, message and outgoing files.",
                file=sys.stderr,
            )
        else:
            print(
                "Cannot verify privacy setup (setup-input).",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

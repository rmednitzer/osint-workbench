"""Exercise the actual Git entry points with local-only synthetic repositories."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "scripts" / "guard_commits.py"
GENERIC = "automation@example.invalid"
CANARY = "unapproved-author@unapproved.example"


@pytest.fixture
def clone(tmp_path):
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "OW_"))}
    personal_config = tmp_path / "synthetic-global"
    original = f"[user]\n\tname = Synthetic\n\temail = {CANARY}\n"
    personal_config.write_text(original)
    environment.update(
        GIT_CONFIG_GLOBAL=str(personal_config),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL="file",
        HOME=str(tmp_path),
    )
    remote = tmp_path / "public.git"
    work = tmp_path / "work"

    def run(*args, cwd=work, data=None, fail=False, env=None):
        proc = subprocess.run(
            args,
            cwd=cwd,
            input=data,
            capture_output=True,
            timeout=20,
            env={**environment, **(env or {})},
        )
        if fail:
            assert proc.returncode != 0
            assert CANARY.encode() not in proc.stdout + proc.stderr
            assert b"refused" in proc.stderr or b"Cannot verify" in proc.stderr
        else:
            assert proc.returncode == 0, proc.stderr
        return proc.stdout.decode().strip()

    def git(*args, **kwargs):
        return run("git", *args, **kwargs)

    git("init", "--quiet", "--initial-branch=main", "seed", cwd=tmp_path)
    seed = tmp_path / "seed"
    git("commit", "--quiet", "--allow-empty", "-m", "Historic fixture", cwd=seed)
    git("clone", "--bare", "--quiet", "seed", str(remote), cwd=tmp_path)
    git("clone", "--quiet", "--no-local", str(remote), str(work), cwd=tmp_path)
    base = git("rev-parse", "HEAD")

    def setup(action="install", **kwargs):
        return run(sys.executable, "-I", str(TOOL), action, "--base", base, **kwargs)

    yield work, remote, git, setup, base
    assert personal_config.read_text() == original


def test_fresh_clone_install_and_normal_push(clone):
    work, remote, git, setup, base = clone
    assert CANARY in git("var", "GIT_AUTHOR_IDENT")
    setup()
    setup()
    setup("verify")
    assert git("rev-parse", "HEAD") == base
    assert not git("status", "--porcelain")
    assert git("config", "--local", "user.email") == GENERIC
    assert git("config", "--local", "user.name") == "Automated Contributor"
    (work / "doc.md").write_text("Local synthetic fixture\n")
    git("add", "doc.md")
    git("commit", "--quiet", "-m", "Add fixture")
    git("push", "--quiet", "origin", "HEAD:refs/heads/topic")
    assert git("log", "-1", "--format=%ae %ce", "topic", cwd=remote) == f"{GENERIC} {GENERIC}"
    assert git("rev-parse", "main", cwd=remote) == base


@pytest.mark.parametrize("role", ["author", "committer", "author-option", "message", "coauthor"])
def test_commit_rejects_unapproved_overrides_and_credits(clone, role):
    _, _, git, setup, base = clone
    setup()
    opts, env, message = [], {}, "Synthetic change"
    if role in ("author", "committer"):
        env["GIT_" + role.upper() + "_EMAIL"] = CANARY
    elif role == "author-option":
        opts.append(f"--author=Synthetic <{CANARY}>")
    elif role == "message":
        message += "\n\n" + CANARY
    else:
        message += f"\n\nCo-authored-by: Synthetic <{CANARY}>"
    git("commit", "--quiet", "--allow-empty", *opts, "-m", message, fail=True, env=env)
    assert git("rev-parse", "HEAD") == base


@pytest.mark.parametrize("leak", ["author", "committer", "message", "file", "filename"])
def test_push_catches_non_head_side_commit_even_after_clean_merge(clone, leak):
    work, remote, git, setup, base = clone
    setup()
    tree = git("rev-parse", "HEAD^{tree}")
    message, env = "Side commit", {}
    if leak in ("author", "committer"):
        env["GIT_" + leak.upper() + "_EMAIL"] = CANARY
    elif leak == "message":
        message += f"\n\nCo-authored-by: Synthetic <{CANARY}>"
    else:
        name = "fixture" if leak == "file" else CANARY
        (work / name).write_text(CANARY if leak == "file" else "data")
        git("add", name)
        file_tree = git("write-tree")
    side = git(
        "commit-tree",
        file_tree if leak in ("file", "filename") else tree,
        "-p",
        base,
        "-m",
        message,
        env=env,
    )
    good = git("commit-tree", tree, "-p", base, "-m", "Safe change")
    merged = git("commit-tree", tree, "-p", good, "-p", side, "-m", "Clean merge")
    git("update-ref", "refs/heads/side", merged)
    # A bad tracking ref cannot hide unpushed commits from the installed snapshot.
    git("update-ref", "refs/remotes/origin/main", merged)
    git("push", "origin", f"{good}:refs/heads/ok", "side:refs/heads/other", fail=True)
    assert git("rev-parse", "HEAD") == base
    assert git("for-each-ref", "--format=%(refname)", cwd=remote) == "refs/heads/main"
    assert not (remote / "objects" / side[:2] / side[2:]).exists()


def test_push_rejects_personal_tagger_and_checks_configured_denylist(clone, tmp_path):
    _, remote, git, setup, _ = clone
    setup()
    git("tag", "-a", "fixture", "-m", "Synthetic", env={"GIT_COMMITTER_EMAIL": CANARY})
    git("push", "origin", "refs/tags/fixture", fail=True)
    policy = tmp_path / "policy"
    policy.write_text('["synthetic-canary"]')
    git("commit", "--quiet", "--allow-empty", "-m", "synthetic-canary")
    git("push", "origin", "main", env={"OW_PRIVATE_DENYLIST": str(policy)}, fail=True)
    assert not git("tag", "--list", cwd=remote)


@pytest.mark.parametrize("conflict", ["hook", "core", "email", "symlink"])
def test_setup_preserves_existing_choices_and_refuses_conflicts(clone, conflict):
    work, _, git, setup, _ = clone
    hook = work / ".git/hooks/pre-push"
    if conflict == "hook":
        hook.write_text("custom")
    elif conflict == "core":
        git("config", "--local", "core.hooksPath", "local-hooks")
    elif conflict == "email":
        git("config", "--local", "user.email", CANARY)
    else:
        hook.symlink_to(work / "absent")
    before = git("config", "--local", "--list")
    setup(fail=True)
    assert git("config", "--local", "--list") == before
    assert not (work / ".git/hooks/ow-publication").exists()
    if conflict == "hook":
        assert hook.read_text() == "custom"
    if conflict == "symlink":
        assert hook.is_symlink()


def test_changed_snapshot_refused_and_malformed_push_fails_closed(clone):
    work, _, git, setup, _ = clone
    setup()
    hook = work / ".git/hooks/pre-push"
    invalid = subprocess.run(
        [str(hook)], cwd=work, input=b"malformed\n", capture_output=True, timeout=10
    )
    assert invalid.returncode != 0 and b"refused" in invalid.stderr
    (work / ".git/hooks/ow-publication/base").write_text("invalid\n")
    setup("verify", fail=True)
    setup(fail=True)
    git("push", "origin", "HEAD:refs/heads/topic", fail=True)


@pytest.mark.parametrize(
    "state",
    [
        "private",
        "unavailable",
        "wrong-viewer",
        "profile-visible",
        "no-alias",
        "extra",
        "default",
        "primary-public",
        "public-list",
        "missing-field",
        "invalid",
    ],
)
def test_web_check_requires_one_private_owner_alias(monkeypatch, capsys, state):
    import json
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(TOOL.parent))
    import guard_commits as guard

    alias = guard.policy.OWNER_NOREPLY
    user_id, login = alias.split("@")[0].split("+")
    viewer = {"login": login, "databaseId": int(user_id), "email": ""}
    owner = {"login": login}
    settings = {
        "owner": owner,
        "viewerDefaultCommitEmail": alias,
        "viewerPossibleCommitEmails": [alias],
    }
    primary = {"visibility": "private", "verified": True, "primary": True, "email": CANARY}
    public = []
    if state == "wrong-viewer":
        viewer["databaseId"] += 1
    if state == "profile-visible":
        viewer["email"] = CANARY
    if state == "extra":
        settings["viewerPossibleCommitEmails"].append(CANARY)
    if state == "no-alias":
        settings["viewerPossibleCommitEmails"] = [CANARY]
    if state == "default":
        settings["viewerDefaultCommitEmail"] = CANARY
    if state == "primary-public":
        primary["visibility"] = "public"
    if state == "public-list":
        public.append(primary)
    if state == "missing-field":
        del viewer["email"]

    def fake_api(command, **kwargs):
        assert command[:4] == ["gh", "api", "--hostname", "github.com"]
        assert "--method" not in command and CANARY not in repr(command)
        assert kwargs["capture_output"] and not kwargs["env"]["GH_DEBUG"]
        if state == "unavailable":
            raise FileNotFoundError
        data = {
            "graphql": {"data": {"viewer": viewer, "repository": settings}},
            "user/emails?per_page=100": [primary],
            "user/public_emails?per_page=100": public,
        }[command[6]]
        return SimpleNamespace(
            returncode=0, stdout=b"{" if state == "invalid" else json.dumps(data).encode()
        )

    monkeypatch.setattr(guard.subprocess, "run", fake_api)
    monkeypatch.setattr(sys, "argv", [str(TOOL), "check-web"])
    old_mask = os.umask(0o077)
    try:
        assert (guard.main() == 0) == (state == "private")
    finally:
        os.umask(old_mask)
    out = capsys.readouterr()
    assert CANARY not in out.out + out.err


@pytest.mark.parametrize(
    "case", ["clean", "push", "bad-title", "bad-body", "bad-merge", "bad-event"]
)
def test_real_ci_step_scans_merge_commit_and_pr_text_with_redacted_output(clone, case, tmp_path):
    import json
    import shutil

    import yaml

    work, _, git, _, base = clone
    (work / "scripts").mkdir()
    shutil.copyfile(TOOL.with_name("check_publication.py"), work / "scripts/check_publication.py")
    git("config", "--local", "user.email", GENERIC)
    git("commit", "--quiet", "--allow-empty", "-m", "Proposed change")
    # Model GitHub's extra merge object with a separately selected author.
    head = git("rev-parse", "HEAD")
    merge = git(
        "commit-tree",
        "HEAD^{tree}",
        "-p",
        base,
        "-p",
        head,
        "-m",
        "Test merge",
        env={
            "GIT_AUTHOR_EMAIL": CANARY if case == "bad-merge" else GENERIC,
            "GIT_COMMITTER_EMAIL": "noreply@github.com",
        },
    )
    git("update-ref", "HEAD", merge)
    event = tmp_path / "event.json"
    event.write_text(
        json.dumps(
            {
                "pull_request": {
                    "title": CANARY if case == "bad-title" else "Update",
                    "body": CANARY if case == "bad-body" else None,
                    "user": {"email": CANARY},
                }
            }
        )
    )
    if case == "bad-event":
        event.write_text("{}")
    workflow = yaml.safe_load((TOOL.parents[1] / ".github/workflows/ci.yml").read_text())
    steps = workflow["jobs"]["repository-policy"]["steps"]
    [command] = [s["run"] for s in steps if "PUBLICATION_BASE" in s.get("env", {})]
    assert "--allow-base-identities" not in command
    result = subprocess.run(
        ["bash", "-c", command],
        cwd=work,
        capture_output=True,
        timeout=15,
        env={
            **os.environ,
            "OW_PRIVATE_DENYLIST": "",
            "GITHUB_EVENT_NAME": "push" if case == "push" else "pull_request",
            "GITHUB_EVENT_PATH": str(event),
            "PUBLICATION_BASE": base,
        },
    )
    assert CANARY.encode() not in result.stdout + result.stderr
    report = json.loads(result.stdout)
    assert report["scanned_commits"] == 2
    assert (result.returncode == 0) == (case in ("clean", "push"))
    if case.startswith("bad-"):
        assert report["findings"][0]["category"] == (
            "pr-event-refused" if case == "bad-event" else "metadata-email"
        )

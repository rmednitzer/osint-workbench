"""Exercise the actual Git entry points with local-only synthetic repositories."""

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "scripts" / "guard_commits.py"
GENERIC = "automation@example.invalid"
CANARY = "unapproved-author@unapproved.example"


@pytest.fixture
def clone(tmp_path, monkeypatch):
    environment = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "OW_"))}
    personal_config = tmp_path / "synthetic-global"
    original = f"[user]\n\tname = Synthetic\n\temail = {CANARY}\n"
    personal_config.write_text(original)
    environment.update(
        GIT_CONFIG_GLOBAL=str(personal_config),
        GIT_CONFIG_NOSYSTEM="1",
        GIT_ALLOW_PROTOCOL="file",
    )
    # Direct hook/CI subprocesses in these tests inherit the same synthetic Git
    # inputs. HOME stays untouched, and no operator Git configuration is selected.
    for key in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM", "GIT_ALLOW_PROTOCOL"):
        monkeypatch.setenv(key, environment[key])
    remote = tmp_path / "public.git"
    work = tmp_path / "work"

    def run(*args, cwd=work, data=None, fail=False, env=None, refusal=None):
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
            if refusal:
                assert proc.stderr == f"Cannot verify privacy setup ({refusal}).\n".encode()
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
        return run(sys.executable, "-I", "-B", str(TOOL), action, "--base", base, **kwargs)

    yield work, remote, git, setup, base
    assert personal_config.read_text() == original


def setup_state(work, *, hooks=None):
    """Record exact clone-local setup inputs without following hook symlinks."""
    hooks = work / ".git/hooks" if hooks is None else hooks
    state = {"config": (work / ".git/config").read_bytes()}
    for path in (hooks, *hooks.rglob("*")):
        info = path.lstat()
        content = None
        if stat.S_ISLNK(info.st_mode):
            content = os.readlink(path)
        elif stat.S_ISREG(info.st_mode):
            content = path.read_bytes()
        state[str(path.relative_to(work))] = (info.st_mode, info.st_uid, info.st_gid, content)
    return state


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


@pytest.mark.parametrize("role", ["AUTHOR", "COMMITTER"])
@pytest.mark.parametrize("field", ["NAME", "EMAIL"])
def test_setup_refuses_environment_identity_before_writes(clone, role, field):
    work, _, _, setup, _ = clone
    before = setup_state(work)
    value = CANARY if field == "EMAIL" else "Changed synthetic name"
    setup(fail=True, env={f"GIT_{role}_{field}": value}, refusal="setup-effective-identity")
    assert setup_state(work) == before


def test_setup_refuses_empty_author_override_before_writes(clone):
    work, _, _, setup, _ = clone
    before = setup_state(work)
    setup(fail=True, env={"GIT_AUTHOR_EMAIL": ""}, refusal="setup-effective-identity")
    assert setup_state(work) == before


def test_setup_argument_refusal_is_fixed_and_preserves_state(clone):
    work, _, _, setup, _ = clone
    before = setup_state(work)
    setup(CANARY, fail=True, refusal="setup-arguments")
    assert "usage:" in setup("--help")
    assert setup_state(work) == before


@pytest.mark.parametrize("scope", ["command", "worktree"])
@pytest.mark.parametrize("value", [CANARY, ""])
def test_setup_refuses_surviving_config_override_before_writes(clone, scope, value):
    work, _, git, setup, _ = clone
    env = {}
    if scope == "command":
        env = {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "user.email",
            "GIT_CONFIG_VALUE_0": value,
        }
    else:
        git("config", "extensions.worktreeConfig", "true")
        git("config", "--worktree", "user.email", value)
    before = setup_state(work)
    worktree_config = work / ".git/config.worktree"
    extra_before = worktree_config.read_bytes() if worktree_config.exists() else None
    setup(fail=True, env=env, refusal="setup-identity-override")
    assert setup_state(work) == before
    assert (worktree_config.read_bytes() if worktree_config.exists() else None) == extra_before


@pytest.mark.parametrize("kind", ["invalid", "matching"])
def test_setup_refuses_private_policy_before_writes(clone, tmp_path, kind):
    work, _, _, setup, _ = clone
    private_policy = tmp_path / "synthetic-policy"
    content = "invalid-json" if kind == "invalid" else '["Automated Contributor"]'
    private_policy.write_text(content)
    before = setup_state(work)
    setup(
        fail=True,
        env={"OW_PRIVATE_DENYLIST": str(private_policy)},
        refusal="setup-policy-input" if kind == "invalid" else "setup-private-policy",
    )
    assert setup_state(work) == before
    assert private_policy.read_text() == content


@pytest.mark.parametrize("case", ["no-global-identity", "approved-command-identity"])
def test_setup_preserves_supported_prospective_identity(clone, tmp_path, case):
    work, _, git, setup, _ = clone
    if case == "no-global-identity":
        # A clone with no hooks directory is supported; retain its sample hooks.
        (work / ".git/hooks").rename(work / ".git/retained-default-hooks")
        empty_config = tmp_path / "synthetic-empty-global"
        empty_config.write_text("")
        env = {"GIT_CONFIG_GLOBAL": str(empty_config)}
    else:
        env = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "user.name",
            "GIT_CONFIG_VALUE_0": "Automated Contributor",
            "GIT_CONFIG_KEY_1": "user.email",
            "GIT_CONFIG_VALUE_1": GENERIC,
        }
    setup(env=env)
    setup("verify", env=env)
    assert git("config", "--local", "user.email") == GENERIC
    assert not git("status", "--porcelain")
    if case == "no-global-identity":
        assert empty_config.read_bytes() == b""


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
    state = setup_state(work)
    before = git("config", "--local", "--list")
    refusal = {
        "hook": "setup-hook-content",
        "core": "setup-hooks-path",
        "email": "setup-local-identity",
        "symlink": "setup-hook-path",
    }[conflict]
    setup(fail=True, refusal=refusal)
    assert setup_state(work) == state
    assert git("config", "--local", "--list") == before
    assert not (work / ".git/hooks/ow-publication").exists()
    if conflict == "hook":
        assert hook.read_text() == "custom"
    if conflict == "symlink":
        assert hook.is_symlink()


def test_setup_refuses_cyclic_hooks_path_without_echo_or_writes(clone):
    work, _, _, setup, _ = clone
    hooks = work / ".git/hooks"
    retained = work / ".git/retained-hooks"
    hooks.rename(retained)
    hooks.symlink_to("hooks", target_is_directory=True)
    before = setup_state(work, hooks=retained)
    link = (hooks.lstat().st_mode, os.readlink(hooks))
    setup(fail=True, refusal="setup-hooks-location")
    assert setup_state(work, hooks=retained) == before
    assert (hooks.lstat().st_mode, os.readlink(hooks)) == link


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
    ("state", "approved"),
    [
        ("owner-alias", True),
        ("generic", True),
        ("other-addresses", True),
        ("personal", False),
        ("wrong-viewer", False),
        ("wrong-owner", False),
        ("unavailable", False),
        ("missing-field", False),
        ("graphql-error", False),
        ("invalid", False),
    ],
)
def test_optional_web_diagnostic_uses_only_the_last_owner_identity(
    monkeypatch, capsys, state, approved
):
    import json
    from types import SimpleNamespace

    monkeypatch.syspath_prepend(str(TOOL.parent))
    import guard_commits as guard

    alias = guard.policy.OWNER_NOREPLY
    user_id, login = alias.split("@")[0].split("+")
    viewer = {"login": login, "databaseId": int(user_id)}
    settings = {"owner": {"login": login}, "viewerDefaultCommitEmail": alias}
    if state == "generic":
        settings["viewerDefaultCommitEmail"] = GENERIC
    if state == "other-addresses":
        viewer["email"] = CANARY
        settings["viewerPossibleCommitEmails"] = [CANARY, alias]
    if state == "personal":
        settings["viewerDefaultCommitEmail"] = CANARY
    if state == "wrong-viewer":
        viewer["databaseId"] += 1
    if state == "wrong-owner":
        settings["owner"]["login"] = "other"
    if state == "missing-field":
        del settings["viewerDefaultCommitEmail"]

    def fake_api(command, **kwargs):
        assert command[:4] == ["gh", "api", "--hostname", "github.com"]
        assert "--method" not in command and CANARY not in repr(command)
        assert command[6] == "graphql"
        assert "viewerPossibleCommitEmails" not in command[-1]
        assert "email" not in command[-1].split()
        assert kwargs["capture_output"] and not kwargs["env"]["GH_DEBUG"]
        if state == "unavailable":
            raise FileNotFoundError
        data = {"data": {"viewer": viewer, "repository": settings}}
        if state == "graphql-error":
            data["errors"] = [{"message": CANARY}]
        return SimpleNamespace(
            returncode=0, stdout=b"{" if state == "invalid" else json.dumps(data).encode()
        )

    monkeypatch.setattr(guard.subprocess, "run", fake_api)
    monkeypatch.setattr(sys, "argv", [str(TOOL), "check-web"])
    old_mask = os.umask(0o077)
    try:
        assert (guard.main() == 0) is approved
    finally:
        os.umask(old_mask)
    out = capsys.readouterr()
    assert "@" not in out.out + out.err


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

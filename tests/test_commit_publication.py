"""Native temporary Git histories; no actual repository identities are read."""

import hashlib
import importlib.util
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest


@pytest.fixture
def checker():
    path = Path(__file__).resolve().parents[1] / "scripts/check_publication.py"
    spec = importlib.util.spec_from_file_location("commit_publication", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def history(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    environment = {
        **os.environ,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_AUTHOR_NAME": "Synthetic Author",
        "GIT_AUTHOR_EMAIL": "automation@example.invalid",
        "GIT_COMMITTER_NAME": "Synthetic Committer",
        "GIT_COMMITTER_EMAIL": "automation@example.invalid",
        "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+0000",
        "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+0000",
    }

    def git(*arguments, input=None, overrides=None):
        result = subprocess.run(
            ["git", "-c", "commit.gpgsign=false", *arguments],
            cwd=repo,
            env={**environment, **(overrides or {})},
            input=input,
            capture_output=True,
            timeout=10,
            check=True,
        )
        return result.stdout.decode().strip()

    git("init", "--quiet")

    def commit(message="Synthetic change", **identities):
        git(
            "commit",
            "--quiet",
            "--allow-empty",
            "--file=-",
            input=message.encode(),
            overrides=identities,
        )
        return git("rev-parse", "HEAD")

    return repo, git, commit


def test_only_new_commit_metadata_is_scanned(checker, history):
    repo, _, commit = history
    canary = "synthetic-historical-private-host"
    base = commit(canary, GIT_AUTHOR_NAME=canary, GIT_AUTHOR_EMAIL="historical@unapproved.example")
    head = commit()
    result = checker.scan_commit_metadata(repo, base, [canary])
    assert result == {"scanned_commits": 1, "findings": []}
    assert canary not in json.dumps(result) and head != base


def test_long_planned_message_keeps_adjacent_identity_checks_bounded(checker, tmp_path):
    message = tmp_path / "planned"
    message.write_text("X" * 150000 + "\na@example.invalid" + "+b@unapproved.example")
    # A missing separator used to trigger repeated full suffix scans. Exercise
    # the real parser under a timeout and retain the trailing private finding.
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            "import json, runpy, sys; from pathlib import Path; "
            "scan = runpy.run_path(sys.argv[1])['scan_message_file']; "
            "print(json.dumps(scan(Path(sys.argv[2]))))",
            checker.__file__,
            str(message),
        ],
        capture_output=True,
        timeout=5,
        check=True,
    )
    assert not result.stderr
    assert json.loads(result.stdout) == [
        {"path": "<planned-message>", "category": "metadata-email"}
    ]


def test_source_and_metadata_preflight_skip_relative_git_programs(checker, history, monkeypatch):
    repo, git, commit = history
    base = commit()
    (repo / "README.md").write_text("Synthetic")
    git("add", "README.md")
    commit()
    # A relative PATH entry is resolved in the checkout when Git is launched.
    # A harmless interpreter in a private fixture directory cannot run Git.
    tools = repo / ".git" / "fixture-tools"
    tools.mkdir()
    (tools / "git").symlink_to(sys.executable)
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.setenv("PATH", str(tools.relative_to(repo)) + os.pathsep + os.environ["PATH"])
    assert checker.selected_files() == ["README.md"]
    assert checker.scan_local_sources(repo)["findings"] == []
    assert checker.scan_commit_metadata(repo, base) == {"scanned_commits": 1, "findings": []}
    monkeypatch.setenv("PATH", ".")
    assert checker.scan_local_sources(repo)["findings"] == [{"category": "local-input-refused"}]
    assert checker.scan_tracked_sources([])["findings"] == [
        {"category": "source-inventory-refused"}
    ]


def test_local_preflight_checks_staged_working_and_new_paths_privately(
    checker, history, tmp_path, monkeypatch, capsys
):
    repo, git, _ = history
    (repo / "docs").mkdir()
    canary = "synthetic-private-canary"
    policy = tmp_path / "private-policy"
    policy.write_text(json.dumps([canary]))
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.setenv("OW_PRIVATE_DENYLIST", str(policy))
    monkeypatch.setattr("sys.argv", ["check_publication.py", "--local"])
    draft = repo / "docs/draft.md"
    draft.write_text(canary.upper())
    git("add", "docs/draft.md")
    staged = git("ls-files", "--stage")
    draft.write_text("public\n")
    other = repo / "docs" / (canary + ".md")
    other.write_text("innocuous contents")
    assert checker.main() == 1
    output = capsys.readouterr()
    assert not output.err and canary not in output.out.casefold() and str(repo) not in output.out
    result = json.loads(output.out)
    assert result["scanned_files"] == 2 and result["scanned_untracked_files"] == 1
    assert result["scanned_index_files"] == 1
    assert result["findings"] == [
        {"path": scope, "position": 1, "category": "private-identifier"}
        for scope in ("<index>", "<untracked>")
    ]
    assert git("ls-files", "--stage") == staged and draft.read_text() == "public\n"
    git("add", "docs/draft.md")
    other.rename(repo / "docs/second.md")
    assert checker.main() == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []
    draft.write_text(canary)
    (repo / "docs/second.md").write_text(canary)
    assert checker.main() == 1
    result = json.loads(capsys.readouterr().out)
    assert [f["path"] for f in result["findings"]] == ["<worktree>", "<untracked>"]
    assert canary not in json.dumps(result)


@pytest.mark.parametrize(
    "kind", ["parent-link", "fifo", "staged-link", "binary", "oversize", "ignored", "unselected"]
)
def test_local_preflight_refuses_unreviewed_inputs_without_path_disclosure(
    checker, history, tmp_path, monkeypatch, kind
):
    repo, git, _ = history
    (repo / "docs").mkdir()
    path = repo / "docs/private-canary"
    path.write_text("public")
    git("add", "docs")
    if kind == "parent-link":
        (repo / "docs").rename(tmp_path / "elsewhere")
        (repo / "docs").symlink_to(tmp_path / "elsewhere")
    elif kind == "fifo":
        path.unlink()
        os.mkfifo(path)
    elif kind == "staged-link":
        path.unlink()
        path.symlink_to(tmp_path / "outside")
        git("add", "docs")
        path.unlink()
        path.write_text("clean")
    elif kind == "binary":
        path.write_bytes(b"public\0hidden")
        git("add", "docs")
        path.write_text("clean")
    elif kind == "oversize":
        monkeypatch.setattr(checker, "MAX_SOURCE_BYTES", 5)
        path.write_text("clean")
    elif kind == "ignored":
        (repo / ".gitignore").write_text("docs/private-canary\n")
    elif kind == "unselected":
        (repo / "private-canary").write_text("public")
    assert checker.scan_local_sources(repo) == {
        "scanned_files": None,
        "findings": [{"category": "local-input-refused"}],
    }


def test_local_preflight_refuses_changed_inventory(checker, history, monkeypatch):
    repo, git, _ = history
    readme = repo / "README.md"
    readme.write_text("initial")
    git("add", "README.md")
    original = checker._working_bytes

    def replace_index(*args):
        data = original(*args)
        readme.write_text("replacement")
        git("add", "README.md")
        return data

    monkeypatch.setattr(checker, "_working_bytes", replace_index)
    assert checker.scan_local_sources(repo)["findings"] == [{"category": "local-input-refused"}]


def test_local_preflight_redacts_artifact_errors_and_refuses_unsafe_ignore_file(
    checker, history, tmp_path, monkeypatch, capsys
):
    repo, _, _ = history
    directory = tmp_path / "synthetic-private-canary"
    monkeypatch.setattr(checker, "ROOT", repo)

    def scan(path):
        monkeypatch.setattr(
            "sys.argv", ["check_publication.py", "--local", "--artifacts", str(path)]
        )
        status = checker.main()
        captured = capsys.readouterr()
        assert "canary" not in captured.out and not captured.err
        return status, json.loads(captured.out)["findings"]

    def refused(path=directory):
        assert scan(path) == (1, [{"path": "<artifact>", "category": "artifact-input-refused"}])

    refused()
    directory.mkdir()
    refused()
    marker = directory / ".gitignore"
    marker.write_bytes(b"*")
    refused()
    with zipfile.ZipFile(directory / "synthetic.whl", "w") as archive:
        archive.writestr("module.py", "public")
    assert scan(directory) == (0, [])
    monkeypatch.chdir(tmp_path)
    assert scan(directory.name) == (0, [])
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    refused(alias / directory.name)
    refused(repo / ".." / directory.name)
    target = tmp_path / "marker"
    marker.rename(target)
    marker.symlink_to(target)
    refused()


@pytest.mark.parametrize("replace_directory", [False, True])
def test_artifact_preflight_refuses_replacement_during_read(
    checker, tmp_path, monkeypatch, replace_directory
):
    directory = tmp_path / "dist"
    directory.mkdir()
    wheel = directory / "synthetic.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("module.py", "public")
    replacement = tmp_path / "replacement"
    if replace_directory:
        replacement.mkdir()
        (replacement / wheel.name).write_bytes(wheel.read_bytes())
    else:
        replacement.write_bytes(wheel.read_bytes())
    original = checker.inspect_text

    def replace_input(name, *args, **kwargs):
        if name == "module.py":
            if replace_directory:
                directory.rename(tmp_path / "original")
                replacement.rename(directory)
            else:
                replacement.replace(wheel)
        return original(name, *args, **kwargs)

    monkeypatch.setattr(checker, "inspect_text", replace_input)
    findings = checker.scan_artifacts(directory)
    assert not replacement.exists()
    category = "artifact-input-refused" if replace_directory else "archive-input-refused"
    assert {"path": "<artifact>", "category": category} in findings


@pytest.mark.parametrize(
    "field",
    ["author-name", "committer-name", "author-email", "committer-email", "message", "trailer"],
)
def test_private_metadata_canaries_fail_without_printing_values(checker, history, field):
    repo, _, commit = history
    base = commit()
    canary = "synthetic-metadata-canary"
    email = canary + "@example.invalid"
    overrides, message = {}, "Synthetic change"
    if field == "author-name":
        overrides["GIT_AUTHOR_NAME"] = canary
    elif field == "committer-name":
        overrides["GIT_COMMITTER_NAME"] = canary
    elif field == "author-email":
        overrides["GIT_AUTHOR_EMAIL"] = email
    elif field == "committer-email":
        overrides["GIT_COMMITTER_EMAIL"] = email
    elif field == "message":
        message = "Synthetic change\n\n" + canary
    else:
        message = "Synthetic change\n\nCo-authored-by: Synthetic <" + email + ">"
    head = commit(message, **overrides)
    result = checker.scan_commit_metadata(repo, base, [canary])
    assert {"commit": head, "category": "private-identifier"} in result["findings"]
    assert canary not in json.dumps(result) and email not in json.dumps(result)


def test_base_cannot_grant_email_even_with_legacy_flag(checker, history, monkeypatch, capsys):
    repo, _, commit = history
    email = "synthetic-public@unapproved.example"
    base = commit(GIT_AUTHOR_EMAIL=email)
    commit("Synthetic change\n\nCo-authored-by: Synthetic <" + email + ">", GIT_AUTHOR_EMAIL=email)
    assert checker.scan_commit_metadata(repo, base)["findings"][0]["category"] == "metadata-email"
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.delenv("OW_PRIVATE_DENYLIST", raising=False)
    monkeypatch.setattr(
        "sys.argv", ["check_publication.py", "--base-revision", base, "--allow-base-identities"]
    )
    assert checker.main() == 1
    result = capsys.readouterr().out
    assert email not in result and json.loads(result)["findings"][0]["category"] == "metadata-email"


def test_identity_from_older_history_is_not_inherited(checker, history):
    repo, _, commit = history
    email = "older-public@unapproved.example"
    commit(GIT_AUTHOR_EMAIL=email)
    base = commit()
    commit(GIT_AUTHOR_EMAIL=email)
    result = checker.scan_commit_metadata(repo, base)
    assert result["findings"][0]["category"] == "metadata-email"


@pytest.mark.parametrize(
    ("author", "committer"),
    [
        ("automation@example.invalid", "automation@example.invalid"),
        ("29139614+renovate[bot]@users.noreply.github.com", "noreply@github.com"),
    ],
)
def test_exact_public_identities_pass_unless_privately_denied(checker, history, author, committer):
    repo, _, commit = history
    base = commit()
    commit(GIT_AUTHOR_EMAIL=author, GIT_COMMITTER_EMAIL=committer)
    assert checker.scan_commit_metadata(repo, base)["findings"] == []
    assert checker.scan_commit_metadata(repo, base, [author])["findings"]


@pytest.mark.parametrize(
    "email",
    [
        "synthetic@noreply.github.com.unapproved.example",
        "noreply" + "@github.com.unapproved.example",
        "123+synthetic[bot]@users.noreply.github.com",
        "Automation@example.invalid",
        "other@example.invalid",
        "web-flow@noreply.github.com",
    ],
)
@pytest.mark.parametrize("role", ["author", "committer", "trailer"])
def test_only_exact_addresses_are_admitted(checker, history, email, role):
    repo, _, commit = history
    base = commit()
    if role == "trailer":
        commit(f"Synthetic change\n\nCo-authored-by: Synthetic <{email}>")
    else:
        commit(**{f"GIT_{role.upper()}_EMAIL": email})
    assert checker.scan_commit_metadata(repo, base)["findings"][0]["category"] == "metadata-email"


def test_web_committer_only_and_split_literal_protection(checker, history):
    repo, _, commit = history
    base = commit()
    commit(GIT_AUTHOR_EMAIL=checker.OWNER_NOREPLY, GIT_COMMITTER_EMAIL="noreply@github.com")
    assert checker.scan_commit_metadata(repo, base)["findings"] == []
    commit(GIT_AUTHOR_EMAIL="noreply@github.com")
    assert checker.scan_commit_metadata(repo, base)["findings"][0]["category"] == "metadata-email"
    last = commit("Synthetic change\n\nCo-authored-by: Synthetic <noreply@github.com>")
    assert {"commit": last, "category": "metadata-email"} in checker.scan_commit_metadata(
        repo, base
    )["findings"]
    split = 'email = "synthetic" + "@unapproved.example"'
    assert "email" in checker.inspect_text("scripts/example.py", split)


def test_only_owner_can_review_the_actual_actions_test_object(
    checker, history, monkeypatch, tmp_path
):
    repo, git, commit = history
    base = commit("Base")
    head = commit("Topic")
    canary = "reviewed@synthetic.example"
    merge = git(
        "commit-tree",
        "HEAD^{tree}",
        "-p",
        base,
        "-p",
        head,
        "-m",
        f"Merge {head} into {base}",
        overrides={
            "GIT_AUTHOR_EMAIL": canary,
            "GIT_COMMITTER_NAME": "GitHub",
            "GIT_COMMITTER_EMAIL": "noreply@github.com",
        },
    )
    git("update-ref", "HEAD", merge)
    event = tmp_path / "event.json"
    actor = 2254290
    digest = hashlib.sha256(f"31:5:{merge}".encode()).hexdigest()
    receipt = f"Reviewed GitHub test merge `sha256:{digest}`"
    before = "Verify the topic."
    pr = {
        "title": "Update",
        "body": before + "\r\n\r\n" + receipt,
        "number": 5,
        "user": {"id": actor},
        "base": {"sha": base, "repo": {"id": 31}},
        "head": {"sha": head, "repo": {"id": 31}},
    }
    data = {
        "action": "edited",
        "changes": {"body": {"from": before}},
        "sender": {"id": actor},
        "repository": {"id": 31, "owner": {"id": actor}},
        "pull_request": pr,
    }
    context = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_REPOSITORY_ID": "31",
        "GITHUB_ACTOR_ID": str(actor),
        "GITHUB_REPOSITORY_OWNER_ID": str(actor),
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_EVENT_PATH": str(event),
        "GITHUB_SHA": merge,
        "GITHUB_REF": "refs/pull/5/merge",
    }
    for key, value in context.items():
        monkeypatch.setenv(key, value)

    def check(count=2):
        event.write_text(json.dumps(data))
        findings, payload = checker.scan_pr_event(event)
        assert not findings
        result = checker.scan_commit_metadata(repo, base, pr_event=payload)
        assert result["scanned_commits"] == count and canary not in json.dumps(result)
        return result["findings"]

    assert check() == []
    refused = [{"commit": merge, "category": "metadata-email"}]
    assert checker.scan_commit_metadata(repo, base)["findings"] == refused
    assert checker.scan_commit_metadata(repo, base, [canary], pr_event=data)["findings"] == [
        {"commit": merge, "category": "private-identifier"}
    ]
    for key in context:
        with monkeypatch.context() as patch:
            patch.delenv(key)
            assert check() == refused
    for target, key, value in [
        (data["sender"], "id", 1),
        (pr["user"], "id", 1),
        (pr["head"]["repo"], "id", 32),
        (pr["head"], "sha", base),
        (pr["base"], "sha", head),
        (pr, "number", 6),
        (data, "action", "synchronize"),
        (data, "changes", {}),
        (pr, "body", before + "\n\n" + receipt.replace(digest, "a" * 64)),
        (pr, "body", "Other changes\n\n" + receipt),
        (data["changes"]["body"], "from", pr["body"]),
    ]:
        with monkeypatch.context() as patch:
            patch.setitem(target, key, value)
            assert check() == refused
    commit("Permanent merge descendant")
    assert check(count=3) == refused


@pytest.mark.parametrize(
    "case", ["side-commit", "extra-address", "message", "committer", "system-author", "tree"]
)
def test_review_does_not_admit_other_metadata_or_content(checker, history, case):
    repo, git, commit = history
    canary = "reviewed@synthetic.example"
    base = commit("Base")
    (repo / "README.md").write_text("Topic")
    git("add", "README.md")
    head = commit("Topic", **({"GIT_AUTHOR_EMAIL": canary} if case == "side-commit" else {}))
    message = f"Merge {head} into {base}"
    if case == "message":
        message += "\n\nCo-authored-by: Synthetic <" + canary + ">"
    merge = git(
        "commit-tree",
        (base if case == "tree" else head) + "^{tree}",
        "-p",
        base,
        "-p",
        head,
        "-m",
        message,
        overrides={
            "GIT_AUTHOR_EMAIL": "noreply@github.com" if case == "system-author" else canary,
            "GIT_AUTHOR_NAME": canary if case == "extra-address" else "Fixture",
            "GIT_COMMITTER_NAME": "GitHub",
            "GIT_COMMITTER_EMAIL": canary if case == "committer" else "noreply@github.com",
        },
    )
    findings = checker._scan_revisions(repo, [merge, head], [], test_merge=(merge, base, head))
    assert findings == [
        {"commit": head if case == "side-commit" else merge, "category": "metadata-email"}
    ]


def test_invalid_or_nonancestor_revision_fails_safely(checker, history):
    repo, git, commit = history
    base = commit()
    git("checkout", "--quiet", "--orphan", "synthetic-other")
    commit("Synthetic unrelated root")
    for revision in (base, "--synthetic-private-revision"):
        result = checker.scan_commit_metadata(repo, revision)
        assert result["findings"] == [{"category": "metadata-revision-unavailable"}]
        assert "synthetic-private" not in json.dumps(result)


def test_merge_range_checks_side_commits_not_only_merge_message(checker, history):
    repo, git, commit = history
    base = commit()
    git("checkout", "--quiet", "-b", "synthetic-side")
    bad = commit("synthetic-side-canary")
    git("checkout", "--quiet", "--detach", base)
    commit("Synthetic main change")
    git("merge", "--quiet", "--no-ff", "synthetic-side", "-m", "Synthetic merge")
    result = checker.scan_commit_metadata(repo, base, ["synthetic-side-canary"])
    assert result["scanned_commits"] == 3
    assert {"commit": bad, "category": "private-identifier"} in result["findings"]


def test_agent_session_link_is_refused_before_merge_and_in_merge_metadata(
    checker, history, tmp_path
):
    repo, git, commit = history
    base = commit()
    git("checkout", "--quiet", "-b", "synthetic-fix")
    commit()
    assert checker.scan_commit_metadata(repo, base)["findings"] == []
    # Synthetic link only; never import an actual session identifier.
    session = "https:" + "//claude.ai/code/synthetic-session-canary"
    message = "Synthetic merge\n\nGenerated with an agent: " + session
    planned = tmp_path / "synthetic-message"
    planned.write_text(message)
    assert checker.scan_message_file(planned) == [
        {"path": "<planned-message>", "category": "unclassified-url"}
    ]
    git("checkout", "--quiet", "--detach", base)
    git("merge", "--quiet", "--no-ff", "synthetic-fix", "-m", message)
    head = git("rev-parse", "HEAD")
    result = checker.scan_commit_metadata(repo, base)
    assert result["findings"] == [{"commit": head, "category": "unclassified-url"}]
    assert session not in json.dumps(result)


@pytest.mark.parametrize(
    "kind", ["fifo", "symlink", "directory", "missing", "oversized", "utf8", "nul"]
)
def test_planned_message_refuses_unsafe_inputs_without_disclosure(checker, tmp_path, kind):
    message = tmp_path / "synthetic-message-path-canary"
    if kind == "fifo":
        os.mkfifo(message, mode=0o600)
    elif kind == "symlink":
        target = tmp_path / "synthetic-target"
        target.write_text("Synthetic message")
        message.symlink_to(target)
    elif kind == "directory":
        message.mkdir()
    elif kind == "oversized":
        with message.open("wb") as stream:
            stream.truncate(checker.MAX_COMMIT_BYTES + 1)
    elif kind in ("utf8", "nul"):
        message.write_bytes(b"\xff" if kind == "utf8" else b"Synthetic\0message")
    assert checker.scan_message_file(message) == [
        {"path": "<planned-message>", "category": "message-input-refused"}
    ]


def test_cli_preflights_public_message_and_applies_private_policy(
    checker, history, tmp_path, monkeypatch, capsys
):
    repo, _, commit = history
    commit()
    message = tmp_path / "synthetic-private-message-path"
    message.write_text(
        "Synthetic public fix\n\nCo-authored-by: Automation <automation@example.invalid>"
    )
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.delenv("OW_PRIVATE_DENYLIST", raising=False)
    monkeypatch.setattr("sys.argv", ["check_publication.py", "--message-file", str(message)])
    assert checker.main() == 0
    assert json.loads(capsys.readouterr().out)["findings"] == []
    canary = "synthetic-message-private-value"
    message.write_text(canary)
    policy = tmp_path / "synthetic-policy"
    policy.write_text(json.dumps([canary]))
    monkeypatch.setenv("OW_PRIVATE_DENYLIST", str(policy))
    assert checker.main() == 1
    output = capsys.readouterr().out
    assert json.loads(output)["findings"] == [
        {"path": "<planned-message>", "category": "private-identifier"}
    ]
    assert canary not in output and str(message) not in output and str(policy) not in output


def test_commit_count_and_byte_limits_fail_closed(checker, history, monkeypatch):
    repo, _, commit = history
    base = commit()
    commit("Synthetic first")
    commit("Synthetic second")
    monkeypatch.setattr(checker, "MAX_NEW_COMMITS", 1)
    assert checker.scan_commit_metadata(repo, base)["findings"] == [
        {"category": "metadata-limit-exceeded"}
    ]
    monkeypatch.setattr(checker, "MAX_NEW_COMMITS", 1000)
    monkeypatch.setattr(checker, "MAX_METADATA_BYTES", 1)
    assert checker.scan_commit_metadata(repo, base)["findings"] == [
        {"category": "metadata-limit-exceeded"}
    ]
    monkeypatch.setattr(checker, "MAX_METADATA_BYTES", 16 * 1024 * 1024)
    monkeypatch.setattr(checker, "MAX_COMMIT_BYTES", 1)
    assert checker.scan_commit_metadata(repo, base)["findings"] == [
        {"category": "metadata-limit-exceeded"}
    ]


def test_cli_uses_external_denylist_and_redacts_identity_message_and_policy_path(
    checker, history, tmp_path, monkeypatch, capsys
):
    repo, _, commit = history
    base = commit()
    canary = "synthetic-private-message"
    commit(canary, GIT_AUTHOR_NAME=canary)
    policy = tmp_path / "synthetic-private-policy.json"
    policy.write_text(json.dumps([canary]))
    monkeypatch.setenv("OW_PRIVATE_DENYLIST", str(policy))
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.setattr("sys.argv", ["check_publication.py", "--base-revision", base])
    assert checker.main() == 1
    captured = capsys.readouterr()
    result = json.loads(captured.out)
    assert result["scanned_commits"] == 1
    assert any(f["category"] == "private-identifier" for f in result["findings"])
    assert canary not in captured.out + captured.err
    assert str(policy) not in captured.out + captured.err


def test_cli_without_base_reports_metadata_not_requested(checker, history, monkeypatch, capsys):
    repo, _, commit = history
    commit(GIT_AUTHOR_EMAIL="unapproved@unapproved.example")
    monkeypatch.delenv("OW_PRIVATE_DENYLIST", raising=False)
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.setattr("sys.argv", ["check_publication.py"])
    assert checker.main() == 0
    assert json.loads(capsys.readouterr().out)["scanned_commits"] is None


def test_invalid_private_policy_fails_without_path_or_contents(
    checker, history, tmp_path, monkeypatch, capsys
):
    repo, _, _ = history
    policy = tmp_path / "synthetic-policy-path-canary.json"
    policy.write_text('{"synthetic-policy-content-canary":')
    monkeypatch.setenv("OW_PRIVATE_DENYLIST", str(policy))
    monkeypatch.setattr(checker, "ROOT", repo)
    monkeypatch.setattr("sys.argv", ["check_publication.py"])
    assert checker.main() == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {"findings": [{"category": "invalid-private-policy"}]}
    assert "canary" not in captured.out + captured.err


def test_malformed_raw_commit_is_not_silently_truncated(checker, history):
    repo, git, commit = history
    base = commit()
    tree = git("rev-parse", "HEAD^{tree}")
    raw = (
        f"tree {tree}\nparent {base}\n"
        "author Synthetic <author@example.invalid> 946684800 +0000\n"
        "committer Synthetic <committer@example.invalid> 946684800 +0000\n\n"
    ).encode() + b"Synthetic message\0synthetic-hidden-canary"
    oid = git("hash-object", "-t", "commit", "--literally", "-w", "--stdin", input=raw)
    git("update-ref", "HEAD", oid)
    result = checker.scan_commit_metadata(repo, base, ["synthetic-hidden-canary"])
    assert result["findings"] == [{"category": "metadata-invalid-commit"}]
    assert "canary" not in json.dumps(result)


def test_metadata_git_invocations_cannot_use_even_local_fetch_transport(checker, history):
    repo, git, commit = history
    commit()
    # Control proves a functioning local synthetic remote; no Internet is involved.
    git("fetch", str(repo), "HEAD")
    with pytest.raises(checker.MetadataError, match="^metadata-revision-unavailable$"):
        checker._git(repo, ["fetch", str(repo), "HEAD"])


@pytest.mark.parametrize("kind", ["fifo", "symlink", "device", "directory", "missing", "oversized"])
def test_real_cli_refuses_unsafe_private_policy_files_without_hanging_or_disclosure(tmp_path, kind):
    policy = tmp_path / "synthetic-private-path-canary"
    if kind == "fifo":
        os.mkfifo(policy, mode=0o600)
    elif kind == "symlink":
        target = tmp_path / "synthetic-private-content-canary.json"
        target.write_text('["synthetic-private-content-canary"]')
        policy.symlink_to(target)
    elif kind == "device":
        policy = Path(os.devnull)
    elif kind == "directory":
        policy.mkdir()
    elif kind == "oversized":
        with policy.open("wb") as stream:
            stream.truncate(1024 * 1024 + 1)
    script = Path(__file__).resolve().parents[1] / "scripts/check_publication.py"
    result = subprocess.run(
        [sys.executable, str(script)],
        env={**os.environ, "OW_PRIVATE_DENYLIST": str(policy)},
        capture_output=True,
        timeout=5,
        check=False,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"findings": [{"category": "invalid-private-policy"}]}
    assert result.stderr == b""
    assert b"canary" not in result.stdout + result.stderr
    assert str(policy).encode() not in result.stdout + result.stderr


@pytest.mark.parametrize("kind", ["directory", "valid", "malformed"])
def test_policy_descriptor_is_closed_on_guard_rejection_parse_failure_and_success(
    checker, tmp_path, monkeypatch, capsys, kind
):
    policy = tmp_path / "synthetic-policy"
    if kind == "directory":
        policy.mkdir()
    else:
        policy.write_text("[]" if kind == "valid" else "{")
    opened = []
    original_open = os.open

    def observed_open(*args, **kwargs):
        fd = original_open(*args, **kwargs)
        opened.append(fd)
        return fd

    monkeypatch.setattr(checker.os, "open", observed_open)
    monkeypatch.setattr(checker, "selected_files", lambda: [])
    monkeypatch.setenv("OW_PRIVATE_DENYLIST", str(policy))
    monkeypatch.setattr("sys.argv", ["check_publication.py"])
    assert checker.main() == (0 if kind == "valid" else 1)
    assert len(opened) == 1
    with pytest.raises(OSError):
        os.fstat(opened[0])
    assert json.loads(capsys.readouterr().out)["findings"] == (
        [] if kind == "valid" else [{"category": "invalid-private-policy"}]
    )

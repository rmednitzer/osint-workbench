"""Execute acceptance and hosted-runner guards with synthetic event states."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"


def workflow(name):
    return yaml.safe_load((WORKFLOWS / name).read_text())


@pytest.mark.parametrize(
    ("audit", "compose", "accepted"),
    [
        ("success", "success", True),
        ("failure", "success", False),
        ("success", "failure", False),
        ("skipped", "success", False),
        ("success", "cancelled", False),
        ("", "success", False),
    ],
)
def test_actual_acceptance_gate_refuses_incomplete_or_failed_work(audit, compose, accepted):
    gate = workflow("ci.yml")["jobs"]["acceptance"]
    result = subprocess.run(
        ["bash", "-eu", "-c", gate["steps"][0]["run"]],
        env={**os.environ, "AUDIT_RESULT": audit, "COMPOSE_RESULT": compose},
        timeout=5,
    )
    assert (result.returncode == 0) == accepted


@pytest.mark.parametrize(
    "failing_input", [None, "/tmp/ow-audit-requirements.txt", "build-constraints.txt"]
)
def test_dependency_audit_runs_both_inputs_and_propagates_each_failure(tmp_path, failing_input):
    steps = workflow("dependency-audit.yml")["jobs"]["dependency-audit"]["steps"]
    audit = next(step for step in steps if "pip-audit" in step.get("run", ""))
    upload = next(
        step for step in steps if step.get("uses", "").startswith("actions/upload-artifact@")
    )
    tool = tmp_path / ".venv/bin/pip-audit"
    tool.parent.mkdir(parents=True)
    tool.write_text(
        '#!/bin/sh\nprintf "%s\\n" "$*" >> calls\n'
        'for arg do test "$arg" != "$FAILING_INPUT" || exit 1; done\n'
    )
    tool.chmod(0o700)
    result = subprocess.run(
        ["bash", "-eu", "-o", "pipefail", "-c", audit["run"]],
        cwd=tmp_path,
        env={**os.environ, "FAILING_INPUT": failing_input or ""},
        timeout=5,
    )
    assert result.returncode == (1 if failing_input else 0)
    reports = {}
    for line in (tmp_path / "calls").read_text().splitlines():
        args = line.split()
        assert {"--require-hashes", "--disable-pip", "--strict"} <= set(args)
        reports[args[args.index("--requirement") + 1]] = args[args.index("--output") + 1]
    assert reports == {
        "/tmp/ow-audit-requirements.txt": "dependency-audit.json",
        "build-constraints.txt": "build-dependency-audit.json",
    }
    assert upload["if"] == "always()"
    assert set(upload["with"]["path"].splitlines()) == set(reports.values())


@pytest.mark.parametrize(
    ("event", "acknowledged", "runner", "accepted"),
    [
        ("pull_request", "true", "github-hosted", True),
        ("push", "true", "github-hosted", True),
        ("workflow_dispatch", "true", "github-hosted", True),
        ("workflow_dispatch", "false", "github-hosted", False),
        ("pull_request", "false", "github-hosted", False),
        ("pull_request", "true", "self-hosted", False),
        ("issue_comment", "true", "github-hosted", False),
    ],
)
def test_compose_execution_guard_keeps_manual_and_host_boundaries(
    event, acknowledged, runner, accepted
):
    guard = workflow("compose-core.yml")["jobs"]["synthetic-core"]["steps"][0]["run"]
    result = subprocess.run(
        ["bash", "-eu", "-c", guard],
        env={
            **os.environ,
            "EVENT_NAME": event,
            "ACKNOWLEDGED": acknowledged,
            "RUNNER_ENVIRONMENT": runner,
        },
        timeout=5,
    )
    assert (result.returncode == 0) == accepted


def test_acceptance_is_wired_to_real_reusable_jobs_and_signing():
    jobs = workflow("ci.yml")["jobs"]
    assert jobs["dependency-audit"]["uses"] == "./.github/workflows/dependency-audit.yml"
    assert jobs["compose-core"]["uses"] == "./.github/workflows/compose-core.yml"
    assert set(jobs["acceptance"]["needs"]) == {"dependency-audit", "compose-core"}
    assert jobs["acceptance"]["if"] == "${{ always() }}"
    assert "acceptance" in jobs["attest-builds"]["needs"]
    for name in ("dependency-audit.yml", "compose-core.yml", "copilot-setup-steps.yml"):
        assert workflow(name)["permissions"] == {"contents": "read"}

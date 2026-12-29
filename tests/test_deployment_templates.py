import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_deployment_templates.py"
spec = importlib.util.spec_from_file_location("deployment_templates", SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def install(tmp_path, profiles):
    for profile in profiles:
        for name in checker.PROFILES[profile]:
            target = tmp_path / checker.DROP_INS.get(name, "") / Path(name).name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((checker.ROOT / Path(name).name).read_bytes())


def test_cli_all_profiles_and_no_private_output(tmp_path):
    install(tmp_path / "systemd", checker.PROFILES)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--offline"]
        + [arg for profile in checker.PROFILES for arg in ("--profile", profile)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0 and result.stderr == ""
    report = json.loads(result.stdout)
    assert len(report["templates"]) == 13
    assert {item["state"] for item in report["templates"]} == {"matches"}
    assert str(tmp_path) not in result.stdout


def test_changed_missing_fifo_symlink_and_size_are_bounded(tmp_path):
    install(tmp_path, ["shared"])
    names = checker.PROFILES["shared"]
    (tmp_path / checker.DROP_INS[names[0]] / names[0]).write_bytes(b"private-canary")
    (tmp_path / names[1]).unlink()
    (tmp_path / names[2]).unlink()
    os.mkfifo(tmp_path / names[2])
    (tmp_path / names[3]).unlink()
    (tmp_path / names[3]).symlink_to(checker.ROOT / names[3])
    (tmp_path / names[4]).write_bytes(b"x" * (checker.MAX_BYTES + 1))
    report, code = checker.check(["shared"], tmp_path)
    states = {item["template"]: item["state"] for item in report["templates"]}
    assert code == 1
    assert [states[name] for name in names] == ["changed", "missing", "unsafe", "unsafe", "unsafe"]
    assert "private-canary" not in json.dumps(report)


@pytest.mark.parametrize("profile", ["shared", "api-shared"])
def test_symlink_dropin_and_root_are_refused(tmp_path, profile):
    real = tmp_path / "real"
    real.mkdir()
    install(real, [profile])
    root_link = tmp_path / "link"
    root_link.symlink_to(real, target_is_directory=True)
    report, code = checker.check([profile], root_link)
    assert code == 1 and {item["state"] for item in report["templates"]} == {"unsafe"}
    dropin = real / checker.DROP_INS[checker.PROFILES[profile][0]]
    dropin.rename(real / "moved")
    dropin.symlink_to(real / "moved", target_is_directory=True)
    report, code = checker.check([profile], real)
    assert code == 1
    assert report["templates"][0]["state"] == "unsafe"


def test_cli_api_shared_without_feed_units(tmp_path):
    root = tmp_path / "systemd"
    dropin = root / "osint-workbench-collect-api.service.d"
    dropin.mkdir(parents=True)
    for name in ("osint-workbench-collect-api.service", "osint-workbench-collect-api.timer"):
        (root / name).write_bytes((checker.ROOT / name).read_bytes())
    shared = "osint-workbench-collect-shared.conf"
    (dropin / shared).write_bytes((checker.ROOT / shared).read_bytes())
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--offline", "--profile", "api", "--profile", "api-shared"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0 and result.stderr == ""
    report = json.loads(result.stdout)
    assert report["format"] == 1
    assert len(report["templates"]) == 3
    assert {item["state"] for item in report["templates"]} == {"matches"}
    assert "osint-workbench-collect-api.service.d/osint-workbench-collect-shared.conf" in {
        item["template"] for item in report["templates"]
    }
    assert not (tmp_path / "systemd/osint-workbench-collect.service.d").exists()
    assert str(tmp_path) not in result.stdout


def test_feed_copy_does_not_replace_missing_api_copy(tmp_path):
    install(tmp_path, ["shared"])
    report, code = checker.check(["api-shared"], tmp_path)
    assert code == 1
    assert report["templates"] == [{"template": checker.API_SHARED, "state": "missing"}]


@pytest.mark.parametrize("changed", ["osint-workbench-collect-shared.conf", checker.API_SHARED])
def test_feed_and_api_sharing_copies_are_checked_independently(tmp_path, changed):
    install(tmp_path, ["shared", "api-shared"])
    target = tmp_path / checker.DROP_INS[changed] / Path(changed).name
    target.write_bytes(b"synthetic-private-drift-canary")
    report, code = checker.check(["shared", "api-shared", "api-shared"], tmp_path)
    states = {item["template"]: item["state"] for item in report["templates"]}
    assert code == 1 and len(states) == 6
    assert states[changed] == "changed"
    assert all(state == "matches" for name, state in states.items() if name != changed)
    assert "synthetic-private-drift-canary" not in json.dumps(report)
    assert str(tmp_path) not in json.dumps(report)


def test_reference_failure_is_distinct_and_unavailable_errors_sanitized(tmp_path, monkeypatch):
    report, code = checker.check(["collector"], tmp_path, reference_root=tmp_path / "absent")
    assert code == 2
    assert {item["state"] for item in report["templates"]} == {"reference_unavailable_or_unsafe"}

    def denied(*args, **kwargs):
        raise PermissionError(13, "private-canary")

    monkeypatch.setattr(checker.os, "open", denied)
    assert checker.read_template(tmp_path, "fixed.service", installed=True) == ("unavailable", None)


def test_unselected_profiles_and_local_overrides_are_not_read(tmp_path):
    install(tmp_path, ["collector"])
    extras = tmp_path / "osint-workbench-collect.service.d"
    extras.mkdir()
    os.mkfifo(extras / "private-override.conf")
    report, code = checker.check(["collector", "collector"], tmp_path)
    assert code == 0 and len(report["templates"]) == 2

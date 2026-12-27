"""Required policy checks for the shipped templates, alongside native systemd verification."""

from pathlib import Path

import pytest

UNITS = Path(__file__).resolve().parents[1] / "config/systemd"
EVIDENCE = "/var/lib/osint-workbench/evidence"
# Service name, account suffix, environment file and maximum start time.
SERVICES = {
    "collect": ("", "collector.env", "15min"),
    "collect-api": ("", "api.env", "150s"),
    "work": ("-worker", "runtime.env", "5min"),
    "health": ("-health", "runtime.env", "60s"),
    "enrich-local-api": ("-enrich", "runtime.env", "10min"),
}
SHARED = "collect-shared.conf"
CREDENTIAL = "api-credential.conf"


def directives(name):
    """Keep repeated assignments and resets. The reference files use one line per setting."""
    sections = {}
    section = None
    for raw in (UNITS / f"osint-workbench-{name}").read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        assert not line.endswith("\\"), "Review multi-line settings before using them here"
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            sections.setdefault(section, [])
        else:
            assert section and "=" in line
            sections[section].append(line)
    return sections


def test_all_reference_units_and_opt_in_drop_ins_are_covered():
    names = {f"{name}.{kind}" for name in SERVICES for kind in ("service", "timer")}
    files = {
        path.name for path in UNITS.iterdir() if path.suffix in {".service", ".timer", ".conf"}
    }
    assert files == {f"osint-workbench-{name}" for name in names | {SHARED, CREDENTIAL}}
    assert directives(SHARED) == {
        "Service": [
            "Group=osint-workbench-evidence",
            "SupplementaryGroups=osint-workbench",
            "StateDirectoryMode=2750",
        ]
    }
    assert directives(CREDENTIAL) == {
        "Service": ["LoadCredential=provider-token:/etc/osint-workbench-secrets/provider-token"]
    }


@pytest.mark.parametrize("name", SERVICES)
def test_service_authority_and_confinement(name):
    account_suffix, environment, timeout = SERVICES[name]
    user = f"osint-workbench{account_suffix}"
    writer = name in {"collect", "collect-api"}
    expected = [
        "Type=oneshot",
        f"User={user}",
        f"Group={user}",
        f"EnvironmentFile=/etc/{user}/{environment}",
        f"Environment=OW_EVIDENCE_ROOT={EVIDENCE}",
        "Environment=PYTHONDONTWRITEBYTECODE=1",
        "UMask=0077",
        f"TimeoutStartSec={timeout}",
        "TimeoutStopSec=15s",
        "KillMode=control-group",
        "SendSIGKILL=yes",
        "Restart=no",
        "TasksMax=32" if writer else "TasksMax=16",
        "CPUQuota=50%" if name == "health" else "CPUQuota=100%",
        "LimitNOFILE=256" if writer else "LimitNOFILE=128",
        "NoNewPrivileges=yes",
        "CapabilityBoundingSet=",
        "AmbientCapabilities=",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "PrivateTmp=yes",
        "PrivateDevices=yes",
        "ProtectClock=yes",
        "ProtectHostname=yes",
        "ProtectKernelTunables=yes",
        "ProtectKernelModules=yes",
        "ProtectKernelLogs=yes",
        "ProtectControlGroups=yes",
        "RestrictNamespaces=yes",
        "RestrictRealtime=yes",
        "RestrictSUIDSGID=yes",
        "LockPersonality=yes",
        "MemoryDenyWriteExecute=yes",
        "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6",
        "StandardOutput=journal",
        "StandardError=journal",
    ]
    if writer:
        expected += [
            "StateDirectory=osint-workbench/evidence",
            "StateDirectoryMode=0700",
            f"WorkingDirectory={EVIDENCE}",
            "MemoryMax=768M",
        ]
    else:
        hidden = ["osint-workbench", "osint-workbench-worker", "osint-workbench-health"]
        expected += [
            "WorkingDirectory=/",
            "SupplementaryGroups=osint-workbench-evidence",
            f"ReadOnlyPaths={EVIDENCE}",
            "InaccessiblePaths=" + " ".join(f"-/etc/{path}" for path in hidden if path != user),
            "MemoryMax=384M" if name == "health" else "MemoryMax=512M",
        ]
    if name == "enrich-local-api":
        expected += [
            "StateDirectory=osint-workbench-enrich",
            "StateDirectoryMode=0700",
            "Environment=OW_INFERENCE_LOCK=/var/lib/osint-workbench-enrich/inference.lock",
            "LoadCredential=local-api-token:/etc/osint-workbench-enrich/local-api-token",
            "IPAddressDeny=any",
            "IPAddressAllow=127.0.0.0/8",
            "IPAddressAllow=::1/128",
        ]

    service = directives(f"{name}.service")["Service"]
    # A '+' prefix on the command would bypass the service identity and sandbox.
    (command,) = [line for line in service if line.startswith("ExecStart=")]
    action = "enrich work" if name == "enrich-local-api" else name
    assert command.startswith(f"ExecStart=/opt/osint-workbench/venv/bin/osint-workbench {action} ")
    service.remove(command)
    # Check the whole section so a later reset or an extra writable path also fails.
    assert sorted(service) == sorted(expected)


@pytest.mark.parametrize("name", SERVICES)
def test_timer_cadence_and_target(name):
    if name in {"collect", "collect-api"}:
        boot, inactive, jitter = "2min", "1min", "15s"
    elif name == "health":
        boot, inactive, jitter = "3min", "1min", "10s"
    else:
        boot, inactive, jitter = "3min", "30s", "5s"
    timer = directives(f"{name}.timer")
    assert sorted(timer["Timer"]) == sorted(
        [
            f"OnBootSec={boot}",
            f"OnUnitInactiveSec={inactive}",
            f"RandomizedDelaySec={jitter}",
            "AccuracySec=1s",
            f"Unit=osint-workbench-{name}.service",
        ]
    )
    assert timer["Install"] == ["WantedBy=timers.target"]

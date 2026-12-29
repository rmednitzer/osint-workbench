"""Command summaries and help paths must remain independent of backend access."""

import argparse
import json
import os
import subprocess
import sys

import pytest

from osint_workbench import cli


@pytest.fixture
def command_parser(monkeypatch):
    class CapturedParser(Exception):
        pass

    def capture(parser, *args, **kwargs):
        raise CapturedParser(parser)

    # Capture the actual command registrations immediately before dispatch.
    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", capture)
    with pytest.raises(CapturedParser) as captured:
        cli.main()
    return captured.value.args[0]


def command_paths(parser, prefix=()):
    yield prefix
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from command_paths(child, (*prefix, name))


def require_summaries(parser):
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        summaries = {}
        for item in action._get_subactions():
            # Argparse emits one entry for a primary command and all its aliases.
            name = item.dest.split(" (", 1)[0]
            child = action.choices[name]
            assert isinstance(item.help, str) and item.help.strip()
            assert item.help != argparse.SUPPRESS and "\n" not in item.help
            assert item.help in " ".join(parser.format_help().split())
            summaries[id(child)] = item.help
        children = {id(child): child for child in action.choices.values()}
        assert summaries.keys() == children.keys(), "a subcommand has no parent-help summary"
        for child in children.values():
            require_summaries(child)


def test_every_registered_command_has_a_one_line_help_summary(command_parser):
    require_summaries(command_parser)
    paths = set(command_paths(command_parser))
    assert {("evaluate", "replay"), ("observation", "history")} <= paths


def test_summary_guard_handles_aliases_and_detects_a_nested_omission(command_parser):
    commands = next(
        action
        for action in command_parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    extra = commands.add_parser(
        "synthetic", aliases=["synthetic-alias"], help="Exercise command aliases"
    )
    children = extra.add_subparsers()
    children.add_parser("described", aliases=["described-alias"], help="Exercise nested aliases")
    require_summaries(command_parser)
    assert ("synthetic-alias", "described-alias") in set(command_paths(command_parser))
    children.add_parser("undocumented", aliases=["undocumented-alias"])
    with pytest.raises(AssertionError, match="no parent-help summary"):
        require_summaries(command_parser)


def test_all_registered_help_paths_ignore_unsafe_backend_configuration(command_parser, tmp_path):
    fifo = tmp_path / "synthetic-configuration-fifo"
    os.mkfifo(fifo, 0o600)
    paths = list(command_paths(command_parser))
    env = {key: value for key, value in os.environ.items() if not key.startswith("OW_")}
    env.update(
        OW_READER_DSN="synthetic-invalid-dsn-canary",
        OW_MIGRATION_DSN="synthetic-invalid-dsn-canary",
        OW_COLLECTOR_DSN="synthetic-invalid-dsn-canary",
        OW_WRITER_DSN="synthetic-invalid-dsn-canary",
        OW_EVIDENCE_ROOT=str(fifo),
        OW_ENCODER_MANIFEST=str(fifo),
        OW_RERANKER_MANIFEST=str(fifo),
        OW_INFERENCE_LOCK=str(fifo),
        OW_MCP_MAX_INFLIGHT="synthetic-invalid-limit",
        CREDENTIALS_DIRECTORY=str(fifo),
    )
    probe = """
import contextlib, io, json, sys
from osint_workbench import cli
paths = json.loads(sys.argv[1])
for path in paths:
    sys.argv = ['osint-workbench', *path, '--help']
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        try:
            cli.main()
        except SystemExit as exc:
            assert exc.code == 0
        else:
            raise AssertionError('help did not terminate argument parsing')
    assert 'usage: osint-workbench' in output.getvalue()
    assert '--help' in output.getvalue()
print(json.dumps({'help_paths': len(paths)}))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe, json.dumps(paths)],
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(result.stdout) == {"help_paths": len(paths)}

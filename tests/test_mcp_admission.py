"""Deterministic budget boundaries complement the actual stdio protocol tests."""

import asyncio
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from osint_workbench import mcp_server
from osint_workbench.errors import WorkbenchError


def test_rate_bucket_refills_at_the_boundary_and_never_accumulates_a_larger_burst():
    clock = SimpleNamespace(now=0.0)
    admission = mcp_server._ToolAdmission(2, 1, clock=lambda: clock.now)
    admission.check_rate()
    admission.check_rate()
    with pytest.raises(WorkbenchError, match="^MCP_RATE_LIMITED$"):
        admission.check_rate()
    clock.now = 0.499
    with pytest.raises(WorkbenchError, match="^MCP_RATE_LIMITED$"):
        admission.check_rate()
    clock.now = 0.5
    admission.check_rate()
    clock.now = 100.0
    admission.check_rate()
    admission.check_rate()
    with pytest.raises(WorkbenchError, match="^MCP_RATE_LIMITED$"):
        admission.check_rate()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("OW_MCP_CALLS_PER_SECOND", "0"),
        ("OW_MCP_CALLS_PER_SECOND", "1001"),
        ("OW_MCP_CALLS_PER_SECOND", "1.5"),
        ("OW_MCP_CALLS_PER_SECOND", "１"),
        ("OW_MCP_MAX_INFLIGHT", ""),
        ("OW_MCP_MAX_INFLIGHT", "33"),
        ("OW_MCP_MAX_INFLIGHT", "9" * 5000),
    ],
)
def test_invalid_operator_limits_fail_closed_with_a_fixed_code(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(WorkbenchError, match="^MCP_CONFIGURATION_INVALID$"):
        mcp_server.make_server(SimpleNamespace())


def test_backend_exception_releases_capacity():
    async def run():
        admission = mcp_server._ToolAdmission(60, 1)

        def fail():
            raise RuntimeError("synthetic-private-exception-canary")

        with pytest.raises(RuntimeError, match="synthetic-private-exception-canary"):
            await admission.run(fail)
        assert await admission.run(lambda: "recovered") == "recovered"

    asyncio.run(run())


def test_executor_submission_failure_returns_the_unused_reservation():
    async def run():
        loop = asyncio.get_running_loop()
        unavailable = ThreadPoolExecutor(max_workers=1)
        unavailable.shutdown()
        loop.set_default_executor(unavailable)
        admission = mcp_server._ToolAdmission(60, 1)
        with pytest.raises(RuntimeError, match="cannot schedule new futures after shutdown"):
            await admission.run(lambda: "must not run")
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        assert await admission.run(lambda: "recovered") == "recovered"

    asyncio.run(run())


def test_submission_failure_after_queuing_fences_the_abandoned_backend(monkeypatch):
    entered, release, completed = threading.Event(), threading.Event(), threading.Event()

    def occupy_executor():
        entered.set()
        assert release.wait(5)

    def fail_thread_adjustment():
        raise RuntimeError("synthetic executor submission failure")

    async def run():
        loop = asyncio.get_running_loop()
        executor = ThreadPoolExecutor(max_workers=1)
        loop.set_default_executor(executor)
        blocker = loop.run_in_executor(None, occupy_executor)
        admission = mcp_server._ToolAdmission(60, 1)
        try:
            async with asyncio.timeout(3):
                while not entered.is_set():
                    await asyncio.sleep(0.01)
            # CPython submits to its queue before adjusting the worker count.
            with monkeypatch.context() as patch:
                patch.setattr(executor, "_adjust_thread_count", fail_thread_adjustment)
                with pytest.raises(RuntimeError, match="synthetic executor submission failure"):
                    await admission.run(completed.set)
        finally:
            release.set()
            await blocker
        assert await admission.run(lambda: "recovered") == "recovered"
        assert not completed.is_set()

    asyncio.run(run())


def test_cancelled_caller_cannot_release_an_admitted_backend_queued_in_the_executor():
    entered, release, completed = threading.Event(), threading.Event(), threading.Event()

    def occupy_executor():
        entered.set()
        assert release.wait(5)

    async def run():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        blocker = asyncio.create_task(asyncio.to_thread(occupy_executor))
        admission = mcp_server._ToolAdmission(60, 1)
        caller = None
        try:
            async with asyncio.timeout(3):
                while not entered.is_set():
                    await asyncio.sleep(0.01)
            caller = asyncio.create_task(admission.run(completed.set))
            # Let the handler reserve its slot and submit to the occupied executor.
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller
            with pytest.raises(WorkbenchError, match="^MCP_BUSY$"):
                await admission.run(lambda: "must not run")
            assert not completed.is_set()
        finally:
            release.set()
            await blocker
        async with asyncio.timeout(3):
            while not completed.is_set():
                await asyncio.sleep(0.01)
        assert await admission.run(lambda: "recovered") == "recovered"

    asyncio.run(run())

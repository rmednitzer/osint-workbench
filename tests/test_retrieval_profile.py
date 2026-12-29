"""Source refusal controls; native authority/restore tests are separate."""

import ast
import copy
import inspect

import psycopg
import pytest

from osint_workbench import recovery, retrieval_profile, vector_index
from osint_workbench.errors import WorkbenchError


def test_migration_and_recovery_path_order_cannot_drift():
    function = ast.parse(inspect.getsource(vector_index.migrate_retrieval)).body[0]
    declaration = next(
        node.value
        for node in ast.walk(function)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "scripts" for target in node.targets)
    )
    assert ast.literal_eval(declaration.generators[0].iter) == retrieval_profile.MIGRATIONS
    assert retrieval_profile.VERSION == len(retrieval_profile.MIGRATIONS)


class Cursor:
    def __init__(self, value=None, rows=None):
        self.value, self.rows = value, rows

    def fetchone(self):
        return self.value

    def fetchmany(self, maximum):
        return self.rows[:maximum]


class Profile:
    def __init__(self, rows=None, *, exists=True, error=None):
        self.rows = [{"version": 6}] if rows is None else rows
        self.exists, self.error, self.queries = exists, error, []

    def execute(self, query, *args):
        self.queries.append(query)
        if "to_regclass" in query:
            return Cursor({"relation": "ow.retrieval_profile_status" if self.exists else None})
        if self.error is not None:
            raise self.error("synthetic private backend canary")
        return Cursor(rows=self.rows)


def test_recorded_version_is_required_instead_of_an_exclusions_view():
    missing = Profile(exists=False)
    assert not retrieval_profile.current(missing)
    assert len(missing.queries) == 1
    assert not retrieval_profile.current(Profile([{"version": 5}]))
    assert retrieval_profile.current(Profile([{"version": 6}]))


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [{"version": None}],
        [{"version": True}],
        [{"version": "6"}],
        [{"version": 0}],
        [{"version": 7}],
        [{"version": 6}, {"version": 6}],
    ],
)
def test_invalid_or_future_recorded_version_never_reports_current(rows):
    with pytest.raises(WorkbenchError, match="^RETRIEVAL_MIGRATION_MISMATCH$"):
        retrieval_profile.current(Profile(rows))


@pytest.mark.parametrize(
    "error,code",
    [
        (psycopg.errors.InsufficientPrivilege, "RETRIEVAL_STATUS_UNAVAILABLE"),
        (psycopg.errors.UndefinedTable, "RETRIEVAL_MIGRATION_MISMATCH"),
    ],
)
def test_projection_failures_have_fixed_codes_without_backend_text(error, code):
    with pytest.raises(WorkbenchError, match="^" + code + "$"):
        retrieval_profile.current(Profile(error=error))


def test_an_actual_backend_failure_is_not_missing_installation():
    with pytest.raises(psycopg.OperationalError):
        retrieval_profile.current(Profile(error=psycopg.OperationalError))


class Uninstalled:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, query, *args):
        if query.startswith("SET TRANSACTION"):
            return Cursor()
        assert query == "SELECT to_regclass('ow.retrieval_active') AS relation"
        return Cursor({"relation": None})


def test_uninstalled_search_is_typed_before_table_or_encoder_access():
    class DB:
        def connect(self):
            return Uninstalled()

    index = object.__new__(vector_index.VectorIndex)
    index.db = DB()
    with pytest.raises(WorkbenchError, match="^RETRIEVAL_UNCONFIGURED$"):
        index.search("synthetic")


def histories(core=17):
    current = {str(i): f"{i:064x}" for i in range(1, 18)}
    current.update({f"retrieval/{i}": f"{100 + i:064x}" for i in range(1, 7)})
    old = {
        k: v for k, v in current.items() if k != "retrieval/6" and not (core == 16 and k == "17")
    }
    return old, current


@pytest.mark.parametrize("core", [16, 17])
def test_only_exact_known_profile5_history_can_gain_the_metadata_view(core):
    old, current = histories(core)
    assert recovery._known_profile5_upgrade(old, current, core)
    assert not recovery._known_profile5_upgrade(current, current, core)
    for key in old:
        changed = copy.copy(old)
        changed[key] = "f" * 64
        assert not recovery._known_profile5_upgrade(changed, current, core)
        missing = copy.copy(old)
        del missing[key]
        assert not recovery._known_profile5_upgrade(missing, current, core)
    for key in ("18", "retrieval/7"):
        assert not recovery._known_profile5_upgrade(old, {**current, key: "f" * 64}, core)
    assert not recovery._known_profile5_upgrade(old, current, 15)


def test_unpublished_core16_profile6_is_not_a_qualified_history():
    _, current = histories()
    never_published = {k: v for k, v in current.items() if k != "17"}
    assert not recovery._known_profile5_upgrade(never_published, current, 16)

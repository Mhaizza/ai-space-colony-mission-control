"""Target migration against a disposable SQLite prerequisite schema."""

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect
from sqlmodel import SQLModel


def migration():
    path = (
        Path(__file__).parents[2] / "migrations/versions/9b2e5c7d1a04_add_mc_workflow_run_grants.py"
    )
    spec = importlib.util.spec_from_file_location("workflow_identity_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_target_upgrade_constraints_and_downgrade(monkeypatch):
    module = migration()
    assert module.down_revision == "8a1f4d6e2c9b"
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as connection:
            SQLModel.metadata.tables["mc_principal"].create(connection)
            monkeypatch.setattr(module, "op", Operations(MigrationContext.configure(connection)))
            module.upgrade()
            schema = inspect(connection)
            assert "mc_workflow_run_grant" in schema.get_table_names()
            columns = {c["name"] for c in schema.get_columns("mc_workflow_run_grant")}
            assert columns == set(SQLModel.metadata.tables["mc_workflow_run_grant"].columns.keys())
            assert len(schema.get_foreign_keys("mc_workflow_run_grant")) == 3
            assert len(schema.get_check_constraints("mc_workflow_run_grant")) == 2
            assert schema.get_unique_constraints("mc_workflow_run_grant")[0]["column_names"] == [
                "secret_digest"
            ]
            module.downgrade()
            assert inspect(connection).get_table_names() == ["mc_principal"]
    finally:
        engine.dispose()


def test_postgresql_ddl_compiles_offline(monkeypatch):
    from io import StringIO

    module = migration()
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql", opts={"as_sql": True, "output_buffer": output}
    )
    monkeypatch.setattr(module, "op", Operations(context))
    module.upgrade()
    assert "TIMESTAMP WITH TIME ZONE" in output.getvalue()
    assert "REFERENCES mc_principal" in output.getvalue()


@pytest.mark.skip(reason="No approved disposable PostgreSQL database; offline DDL only")
def test_postgresql_live_migration():
    pass

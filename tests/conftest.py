"""Most tests need nothing external. Tests that touch Postgres use the `db` fixture, which skips
them when no database is reachable (CI provides one; see .github/workflows/ci.yml)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Force a dedicated test database regardless of what's in .env - the `db` fixture drops and
# recreates tables, so it must never point at a real dev/prod database.
os.environ["MOMZILLA_DATABASE_URL"] = os.environ.get(
    "MOMZILLA_TEST_DATABASE_URL", "postgresql://postgres@localhost:5432/momzilla_test"
)

import pytest  # noqa: E402

_reachable = None


def _postgres_reachable() -> bool:
    global _reachable
    if _reachable is None:
        import psycopg
        try:
            psycopg.connect(os.environ["MOMZILLA_DATABASE_URL"], connect_timeout=3).close()
            _reachable = True
        except Exception:  # noqa: BLE001
            _reachable = False
    return _reachable


@pytest.fixture
def db():
    """Fresh tables for one test. Skips the test when Postgres isn't available."""
    if not _postgres_reachable():
        if os.environ.get("MOMZILLA_REQUIRE_DB"):          # CI: a missing database is a failure
            pytest.fail("MOMZILLA_REQUIRE_DB is set but Postgres is not reachable")
        pytest.skip("Postgres not reachable at MOMZILLA_TEST_DATABASE_URL")
    from backend import db as dbmod
    with dbmod.get_pool().connection() as conn:
        conn.execute("DROP TABLE IF EXISTS escalations, students, counselors CASCADE")
    dbmod.init_db()
    yield dbmod

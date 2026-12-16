"""Create the Orbis v1 tables (orbis_*, schema_orbis.sql), the learning tables (schema_learning.sql) and the place
data tables (fetch_engine/schema.sql: fetched_pois, orbis_place_signals, orbis_place_season) in the database at
DATABASE_URL. Idempotent (CREATE ... IF NOT EXISTS, ADD COLUMN IF NOT EXISTS), never drops or renames anything.

Usage: python scripts/apply_orbis_schema.py
Use the Supabase session pooler connection string (the direct host is IPv6-only). The URL is never printed.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.config import REPO_ROOT  # noqa: E402  (loads .env)
from backend.app.events.store import apply_learning_schema  # noqa: E402
from backend.app.services.pg_store import apply_schema  # noqa: E402
from fetch_engine.db import apply_schema as apply_place_data_schema  # noqa: E402
from fetch_engine.config import require_env  # noqa: E402


def main() -> None:
    tables = apply_schema(require_env("DATABASE_URL"))
    print(f"Applied {Path(REPO_ROOT, 'backend/app/services/schema_orbis.sql').name}; orbis tables now present:")

    for table in tables:
        print(f"  {table}")

    learning = apply_learning_schema(require_env("DATABASE_URL"))
    print("Applied schema_learning.sql; learning tables now present:")

    for table in learning:
        print(f"  {table}")

    apply_place_data_schema()  # reads DATABASE_URL itself; the URL is never printed
    print("Applied fetch_engine/schema.sql: fetched_pois, orbis_place_signals, orbis_place_season.")


if __name__ == "__main__":
    main()

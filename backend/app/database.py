import logging
from contextlib import contextmanager

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.errors import ApiError
from app.supabase_config import configured_schema, schema_name

logger = logging.getLogger(__name__)


class PostgresDatabase:
    def __init__(self, database_url: str, schema: str | None = None):
        self.database_url = database_url
        self.schema = configured_schema() if schema is None else schema_name(schema)

    @contextmanager
    def connect(self):
        if not self.database_url:
            raise ApiError(503, "DATABASE_UNAVAILABLE", "Database is not configured.")
        try:
            with psycopg.connect(
                self.database_url, row_factory=dict_row, connect_timeout=5
            ) as connection:
                connection.execute(
                    sql.SQL("SET LOCAL search_path TO {}").format(
                        sql.Identifier(self.schema)
                    )
                )
                yield connection
        except psycopg.OperationalError as error:
            logger.error("PostgreSQL operation failed: %s", type(error).__name__)
            raise ApiError(
                503, "DATABASE_UNAVAILABLE", "Database is temporarily unavailable."
            ) from error


def document_record(row: dict) -> dict:
    return {
        **row["data"],
        **{key: row[key] for key in ("id", "account_id", "created_at", "updated_at")},
        **(
            {"tax_profile_id": row["tax_profile_id"]} if "tax_profile_id" in row else {}
        ),
    }

import logging
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row

from app.errors import ApiError

logger = logging.getLogger(__name__)


class PostgresDatabase:
    def __init__(self, database_url: str):
        self.database_url = database_url

    @contextmanager
    def connect(self):
        if not self.database_url:
            raise ApiError(503, "DATABASE_UNAVAILABLE", "Database is not configured.")
        try:
            with psycopg.connect(
                self.database_url, row_factory=dict_row, connect_timeout=5
            ) as connection:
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

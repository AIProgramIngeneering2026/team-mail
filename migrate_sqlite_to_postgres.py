
import argparse
import os
import sqlite3

import psycopg
from psycopg.rows import dict_row

from storage import PostgresStorage


def _check_row(actual, expected, table, key_name):
    if actual is None:
        raise RuntimeError(
            f"Запись {expected[key_name]!r} отсутствует в PostgreSQL: {table}"
        )

    if actual != expected:
        raise RuntimeError(
            f"Обнаружено несовпадение данных после переноса: {table}, "
            f"{key_name}={expected[key_name]!r}"
        )


def migrate_sqlite_to_postgres(sqlite_path, database_url):
    """
    Переносит jobs, job_history и idempotency_keys
    из SQLite в PostgreSQL.

    Существующие записи не перезаписываются.
    Если запись с таким ключом уже есть, её содержимое проверяется.
    """

    if not os.path.isfile(sqlite_path):
        raise FileNotFoundError(
            f"Файл SQLite не найден: {sqlite_path}"
        )

    # Создаём схему PostgreSQL с помощью штатных миграций проекта.
    PostgresStorage(database_url)

    with sqlite3.connect(sqlite_path) as source:
        source.row_factory = sqlite3.Row

        jobs = [
            dict(row)
            for row in source.execute(
                """
                SELECT id, state, recipient, channel, text,
                       result_json, reason
                FROM jobs
                ORDER BY id
                """
            ).fetchall()
        ]

        history = [
            dict(row)
            for row in source.execute(
                """
                SELECT job_id, sequence, command, state
                FROM job_history
                ORDER BY job_id, sequence
                """
            ).fetchall()
        ]

        idempotency_keys = [
            dict(row)
            for row in source.execute(
                """
                SELECT key, request_hash, job_id
                FROM idempotency_keys
                ORDER BY key
                """
            ).fetchall()
        ]

    with psycopg.connect(
        database_url,
        connect_timeout=5,
        row_factory=dict_row,
    ) as target:

        # Сначала переносим задания, поскольку остальные таблицы
        # ссылаются на jobs.id.
        for job in jobs:
            target.execute(
                """
                INSERT INTO jobs (
                    id, state, recipient, channel, text,
                    result_json, reason
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    job["id"],
                    job["state"],
                    job["recipient"],
                    job["channel"],
                    job["text"],
                    job["result_json"],
                    job["reason"],
                ),
            )

            actual = target.execute(
                """
                SELECT id, state, recipient, channel, text,
                       result_json, reason
                FROM jobs
                WHERE id = %s
                """,
                (job["id"],),
            ).fetchone()

            _check_row(actual, job, "jobs", "id")

        # Переносим историю состояний.
        for item in history:
            target.execute(
                """
                INSERT INTO job_history (
                    job_id, sequence, command, state
                )
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (job_id, sequence) DO NOTHING
                """,
                (
                    item["job_id"],
                    item["sequence"],
                    item["command"],
                    item["state"],
                ),
            )

            actual = target.execute(
                """
                SELECT job_id, sequence, command, state
                FROM job_history
                WHERE job_id = %s AND sequence = %s
                """,
                (item["job_id"], item["sequence"]),
            ).fetchone()

            _check_row(
                actual,
                item,
                "job_history",
                "job_id",
            )

        # Переносим ключи идемпотентности.
        for item in idempotency_keys:
            target.execute(
                """
                INSERT INTO idempotency_keys (
                    key, request_hash, job_id
                )
                VALUES (%s, %s, %s)
                ON CONFLICT (key) DO NOTHING
                """,
                (
                    item["key"],
                    item["request_hash"],
                    item["job_id"],
                ),
            )

            actual = target.execute(
                """
                SELECT key, request_hash, job_id
                FROM idempotency_keys
                WHERE key = %s
                """,
                (item["key"],),
            ).fetchone()

            _check_row(
                actual,
                item,
                "idempotency_keys",
                "key",
            )

    return {
        "jobs": len(jobs),
        "history": len(history),
        "idempotency_keys": len(idempotency_keys),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Перенос данных SQLite в PostgreSQL"
    )
    parser.add_argument("sqlite_path")
    parser.add_argument(
        "--database-url",
        default=os.environ.get("DATABASE_URL"),
    )
    args = parser.parse_args()

    if not args.database_url:
        parser.error(
            "Укажите --database-url или переменную DATABASE_URL"
        )

    result = migrate_sqlite_to_postgres(
        args.sqlite_path,
        args.database_url,
    )

    print("Перенос завершён успешно.")
    print(f"Jobs: {result['jobs']}")
    print(f"История: {result['history']}")
    print(
        f"Ключи идемпотентности: "
        f"{result['idempotency_keys']}"
    )


if __name__ == "__main__":
    main()

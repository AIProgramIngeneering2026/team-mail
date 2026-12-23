
import json
import os
import sqlite3
import threading
from pathlib import Path
from typing import Callable, Protocol
from contextlib import contextmanager

from job import Job


class IdempotencyConflictError(Exception):
    code = "idempotency_conflict"


class JobNotFoundError(Exception):
    code = "not_found"


class Storage(Protocol):
    def check_connection(self) -> bool:
        ...

    def get_job(self, job_id: str) -> Job | None:
        ...

    def create_job_idempotent(
        self,
        key: str,
        request_hash: str,
        factory: Callable[[], Job],
    ) -> tuple[Job, bool]:
        ...

    def list_jobs(self, status=None, limit=20, offset=0) -> list[Job]:
        ...

    def transition_job(self, job_id: str, command: str) -> Job:
        ...


class InMemoryStorage:
    """Хранилище в памяти для модульных тестов."""

    def __init__(self):
        self.jobs = {}
        self.keys = {}
        self.lock = threading.Lock()

    def check_connection(self):
        return True

    def get_job(self, job_id):
        return self.jobs.get(job_id)

    def create_job_idempotent(self, key, request_hash, factory):
        with self.lock:
            if key in self.keys:
                old_hash, job_id = self.keys[key]

                if old_hash != request_hash:
                    raise IdempotencyConflictError()

                return self.jobs[job_id], True

            job = factory()
            self.jobs[job.id] = job
            self.keys[key] = (request_hash, job.id)
            return job, False

    def list_jobs(self, status=None, limit=20, offset=0):
        jobs = list(self.jobs.values())

        if status:
            jobs = [job for job in jobs if job.state == status]

        return jobs[offset:offset + limit]

    def transition_job(self, job_id, command):
        with self.lock:
            job = self.jobs.get(job_id)

            if job is None:
                raise JobNotFoundError()

            job.transition(command)
            return job


class SQLiteStorage:
    """Постоянное хранилище заданий в SQLite."""

    def __init__(self, db_path="notifications.db"):
        self.db_path = str(db_path)
        self.run_migrations()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(
            self.db_path,
            timeout=10,
        )
        connection.row_factory = sqlite3.Row

        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def check_connection(self):
        with self.connect() as connection:
            connection.execute("SELECT 1").fetchone()
        return True

    def run_migrations(self):
        migrations_dir = Path(__file__).parent / "migrations"

        with self.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY
                )
                """
            )

            for migration in sorted(migrations_dir.glob("*.sql")):
                version = migration.name

                applied = connection.execute(
                    "SELECT version FROM schema_migrations WHERE version = ?",
                    (version,),
                ).fetchone()

                if applied:
                    continue

                connection.executescript(
                    migration.read_text(encoding="utf-8")
                )
                connection.execute(
                    "INSERT INTO schema_migrations (version) VALUES (?)",
                    (version,),
                )

    def _job_from_row(self, row, history):
        return Job(
            id=row["id"],
            state=row["state"],
            recipient=row["recipient"],
            channel=row["channel"],
            text=row["text"],
            result=json.loads(row["result_json"])
            if row["result_json"] else None,
            reason=row["reason"],
            history=history,
        )

    def _get_job(self, connection, job_id):
        row = connection.execute(
            "SELECT * FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()

        if row is None:
            return None

        history_rows = connection.execute(
            """
            SELECT command, state
            FROM job_history
            WHERE job_id = ?
            ORDER BY sequence
            """,
            (job_id,),
        ).fetchall()

        history = [
            (item["command"], item["state"])
            for item in history_rows
        ]

        return self._job_from_row(row, history)

    def get_job(self, job_id):
        with self.connect() as connection:
            return self._get_job(connection, job_id)

    def _save_job(self, connection, job):
        connection.execute(
            """
            INSERT INTO jobs (
                id, state, recipient, channel, text, result_json, reason
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                state = excluded.state,
                recipient = excluded.recipient,
                channel = excluded.channel,
                text = excluded.text,
                result_json = excluded.result_json,
                reason = excluded.reason
            """,
            (
                job.id,
                job.state,
                job.recipient,
                job.channel,
                job.text,
                json.dumps(job.result, ensure_ascii=False)
                if job.result is not None else None,
                job.reason,
            ),
        )

        connection.execute(
            "DELETE FROM job_history WHERE job_id = ?",
            (job.id,),
        )

        for sequence, (command, state) in enumerate(job.history):
            connection.execute(
                """
                INSERT INTO job_history (
                    job_id, sequence, command, state
                )
                VALUES (?, ?, ?, ?)
                """,
                (job.id, sequence, command, state),
            )

    def create_job_idempotent(self, key, request_hash, factory):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            existing = connection.execute(
                """
                SELECT request_hash, job_id
                FROM idempotency_keys
                WHERE key = ?
                """,
                (key,),
            ).fetchone()

            if existing:
                if existing["request_hash"] != request_hash:
                    raise IdempotencyConflictError()

                job = self._get_job(connection, existing["job_id"])
                return job, True

            job = factory()
            self._save_job(connection, job)

            connection.execute(
                """
                INSERT INTO idempotency_keys (key, request_hash, job_id)
                VALUES (?, ?, ?)
                """,
                (key, request_hash, job.id),
            )

            return job, False

    def list_jobs(self, status=None, limit=20, offset=0):
        with self.connect() as connection:
            if status:
                rows = connection.execute(
                    """
                    SELECT id FROM jobs
                    WHERE state = ?
                    ORDER BY rowid DESC
                    LIMIT ? OFFSET ?
                    """,
                    (status, limit, offset),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT id FROM jobs
                    ORDER BY rowid DESC
                    LIMIT ? OFFSET ?
                    """,
                    (limit, offset),
                ).fetchall()

            return [
                self._get_job(connection, row["id"])
                for row in rows
            ]

    def transition_job(self, job_id, command):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            job = self._get_job(connection, job_id)

            if job is None:
                raise JobNotFoundError()

            job.transition(command)
            self._save_job(connection, job)
            return job


class PostgresStorage:
    """Постоянное хранилище заданий в PostgreSQL."""

    def __init__(self, dsn=None):
        self.dsn = dsn or os.environ.get("DATABASE_URL")

        if not self.dsn:
            raise ValueError(
                "Не задан DATABASE_URL для подключения к PostgreSQL"
            )

        self.run_migrations()

    @contextmanager
    def connect(self):
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as error:
            raise RuntimeError(
                "Для PostgreSQL установите зависимость psycopg[binary]"
            ) from error

        connection = psycopg.connect(
            self.dsn,
            connect_timeout=5,
            row_factory=dict_row,
        )

        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def check_connection(self):
        with self.connect() as connection:
            connection.execute("SELECT 1").fetchone()
        return True

    def run_migrations(self):
        migrations_dir = Path(__file__).parent / "migrations"

        with self.connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version TEXT PRIMARY KEY
                )
                """
            )

            for migration in sorted(migrations_dir.glob("*.sql")):
                version = migration.name

                applied = connection.execute(
                    "SELECT version FROM schema_migrations WHERE version = %s",
                    (version,),
                ).fetchone()

                if applied:
                    continue

                sql = migration.read_text(encoding="utf-8")

                for statement in sql.split(";"):
                    statement = statement.strip()

                    if statement:
                        connection.execute(statement)

                connection.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s)",
                    (version,),
                )

    def _job_from_row(self, row, history):
        return Job(
            id=row["id"],
            state=row["state"],
            recipient=row["recipient"],
            channel=row["channel"],
            text=row["text"],
            result=json.loads(row["result_json"])
            if row["result_json"] else None,
            reason=row["reason"],
            history=history,
        )

    def _get_job(self, connection, job_id):
        row = connection.execute(
            "SELECT * FROM jobs WHERE id = %s",
            (job_id,),
        ).fetchone()

        if row is None:
            return None

        history_rows = connection.execute(
            """
            SELECT command, state
            FROM job_history
            WHERE job_id = %s
            ORDER BY sequence
            """,
            (job_id,),
        ).fetchall()

        history = [
            (item["command"], item["state"])
            for item in history_rows
        ]

        return self._job_from_row(row, history)

    def get_job(self, job_id):
        with self.connect() as connection:
            return self._get_job(connection, job_id)

    def _save_job(self, connection, job):
        connection.execute(
            """
            INSERT INTO jobs (
                id, state, recipient, channel, text, result_json, reason
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT(id) DO UPDATE SET
                state = EXCLUDED.state,
                recipient = EXCLUDED.recipient,
                channel = EXCLUDED.channel,
                text = EXCLUDED.text,
                result_json = EXCLUDED.result_json,
                reason = EXCLUDED.reason
            """,
            (
                job.id,
                job.state,
                job.recipient,
                job.channel,
                job.text,
                json.dumps(job.result, ensure_ascii=False)
                if job.result is not None else None,
                job.reason,
            ),
        )

        connection.execute(
            "DELETE FROM job_history WHERE job_id = %s",
            (job.id,),
        )

        for sequence, (command, state) in enumerate(job.history):
            connection.execute(
                """
                INSERT INTO job_history (
                    job_id, sequence, command, state
                )
                VALUES (%s, %s, %s, %s)
                """,
                (job.id, sequence, command, state),
            )

    def create_job_idempotent(self, key, request_hash, factory):
        with self.connect() as connection:
            # Блокируем параллельное создание задания с тем же ключом.
            # Коллизия hashtext безопасна: она только сериализует запросы.
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (key,),
            )

            existing = connection.execute(
                """
                SELECT request_hash, job_id
                FROM idempotency_keys
                WHERE key = %s
                """,
                (key,),
            ).fetchone()

            if existing:
                if existing["request_hash"] != request_hash:
                    raise IdempotencyConflictError()

                job = self._get_job(connection, existing["job_id"])
                return job, True

            job = factory()
            self._save_job(connection, job)

            connection.execute(
                """
                INSERT INTO idempotency_keys (key, request_hash, job_id)
                VALUES (%s, %s, %s)
                """,
                (key, request_hash, job.id),
            )

            return job, False

    def list_jobs(self, status=None, limit=20, offset=0):
        with self.connect() as connection:
            if status:
                rows = connection.execute(
                    """
                    SELECT id FROM jobs
                    WHERE state = %s
                    ORDER BY id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (status, limit, offset),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT id FROM jobs
                    ORDER BY id DESC
                    LIMIT %s OFFSET %s
                    """,
                    (limit, offset),
                ).fetchall()

            return [
                self._get_job(connection, row["id"])
                for row in rows
            ]

    def transition_job(self, job_id, command):
        with self.connect() as connection:
            job = self._get_job(connection, job_id)

            if job is None:
                raise JobNotFoundError()

            job.transition(command)
            self._save_job(connection, job)
            return job

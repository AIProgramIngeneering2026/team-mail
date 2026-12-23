
import json
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from job import Job
from migrate_sqlite_to_postgres import migrate_sqlite_to_postgres
from storage import SQLiteStorage, PostgresStorage


DATABASE_URL = os.environ.get("DATABASE_URL")
JOB_ID = "p7-sqlite-migration-demo-job"
IDEMPOTENCY_KEY = "p7-sqlite-migration-demo-key"


def main():
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL не задан")

    with tempfile.TemporaryDirectory() as temp_dir:
        sqlite_path = str(Path(temp_dir) / "legacy.sqlite")

        # 1. Создаём прежнюю SQLite-базу и демонстрационную Job.
        old_storage = SQLiteStorage(sqlite_path)

        demo_job = Job(
            id=JOB_ID,
            state="accepted",
            recipient="demo@example.test",
            channel="email",
            text="Практика 7: проверка переноса",
            history=[("create", "accepted")],
        )

        old_storage.create_job_idempotent(
            IDEMPOTENCY_KEY,
            "p7-migration-demo-hash",
            lambda: demo_job,
        )

        original = old_storage.get_job(JOB_ID)
        if original is None:
            raise AssertionError("Job не создалась в SQLite")

        # 2. Переносим SQLite -> PostgreSQL.
        counts = migrate_sqlite_to_postgres(
            sqlite_path,
            DATABASE_URL,
        )

        if counts["jobs"] != 1:
            raise AssertionError(
                f"Ожидалась одна Job, получено: {counts['jobs']}"
            )

        # 3. Проверяем данные и историю непосредственно в PostgreSQL.
        postgres_storage = PostgresStorage(DATABASE_URL)
        migrated = postgres_storage.get_job(JOB_ID)

        if migrated is None:
            raise AssertionError(
                "Перенесённая Job не найдена в PostgreSQL"
            )

        if migrated.id != original.id:
            raise AssertionError("Изменился job_id")

        if migrated.state != original.state:
            raise AssertionError("Изменился статус Job")

        if migrated.history != original.history:
            raise AssertionError("Не совпадает история Job")

        # 4. Проверяем доступность записи через API приложения.
        url = f"http://127.0.0.1:5000/jobs/{JOB_ID}"

        with urllib.request.urlopen(url, timeout=5) as response:
            api_job = json.loads(response.read().decode("utf-8"))

        if api_job["id"] != JOB_ID:
            raise AssertionError("API вернул другой job_id")

        if api_job["status"] != "accepted":
            raise AssertionError("API вернул неправильный статус")

        if api_job["recipient"] != "demo@example.test":
            raise AssertionError("API вернул неправильного получателя")

        if api_job["text"] != "Практика 7: проверка переноса":
            raise AssertionError("API вернул неправильный текст")

        print("SQLite -> PostgreSQL migration: SUCCESS")
        print(f"Перенесённая Job: {JOB_ID}")
        print(f"Статус через API: {api_job['status']}")
        print("История Job сохранена.")
        print("API успешно вернул запись из PostgreSQL.")


if __name__ == "__main__":
    main()

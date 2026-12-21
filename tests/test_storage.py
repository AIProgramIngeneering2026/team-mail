
import tempfile
import unittest
from pathlib import Path

from job import Job
from storage import SQLiteStorage


class SQLiteStorageTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = str(
            Path(self.temp_dir.name) / "test.db"
        )
        self.storage = SQLiteStorage(self.db_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_migrations_create_tables_on_empty_database(self):
        with self.storage.connect() as connection:
            tables = {
                row["name"]
                for row in connection.execute(
                    """
                    SELECT name FROM sqlite_master
                    WHERE type = 'table'
                    """
                ).fetchall()
            }

        self.assertIn("jobs", tables)
        self.assertIn("job_history", tables)
        self.assertIn("idempotency_keys", tables)

    def test_job_survives_storage_restart(self):
        job = Job.create(
            recipient="user@example.com",
            channel="email",
            text="Тест",
        )
        job.transition("start")
        job.result = {"provider_message_id": "test-123"}
        job.transition("finish")

        self.storage.create_job_idempotent(
            "restart-key",
            "request-hash",
            lambda: job,
        )

        new_storage = SQLiteStorage(self.db_path)
        restored = new_storage.get_job(job.id)

        self.assertIsNotNone(restored)
        self.assertEqual(restored.state, "delivered")
        self.assertEqual(
            restored.result["provider_message_id"],
            "test-123",
        )
        self.assertEqual(len(restored.history), 3)


if __name__ == "__main__":
    unittest.main()

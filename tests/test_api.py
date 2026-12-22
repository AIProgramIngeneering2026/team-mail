
import unittest
from unittest.mock import Mock

from api import create_app

import tempfile
from pathlib import Path

from storage import InMemoryStorage, SQLiteStorage

class ApiTests(unittest.TestCase):

    def setUp(self):
        self.storage = InMemoryStorage()
        self.app = self.create_test_app(self.storage)
        self.client = self.app.test_client()

    def create_request(self, key="test-key", data=None):
        if data is None:
            data = {
                "recipient": "user@example.com",
                "channel": "email",
                "text": "Тестовое уведомление",
            }

        return self.client.post(
            "/jobs",
            json=data,
            headers={"Idempotency-Key": key},
        )

    def test_create_get_status_and_result(self):
        response = self.create_request()

        self.assertEqual(response.status_code, 201)
        job_id = response.get_json()["id"]

        status_response = self.client.get(f"/jobs/{job_id}")
        self.assertEqual(status_response.status_code, 200)
        self.assertEqual(
            status_response.get_json()["status"],
            "delivered",
        )

        result_response = self.client.get(
            f"/jobs/{job_id}/result"
        )
        self.assertEqual(result_response.status_code, 200)
        self.assertEqual(
            result_response.get_json()["result"]["provider_message_id"],
            "email-demo-001",
        )

    def test_missing_idempotency_key(self):
        response = self.client.post(
            "/jobs",
            json={
                "recipient": "user@example.com",
                "channel": "email",
                "text": "Текст",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["error"]["code"],
            "validation_error",
        )

    def test_unknown_channel_has_unified_error(self):
        response = self.create_request(
            data={
                "recipient": "user@example.com",
                "channel": "unknown",
                "text": "Текст",
            },
        )

        self.assertEqual(response.status_code, 400)
        error = response.get_json()["error"]
        self.assertEqual(error["code"], "unknown_operation")
        self.assertIn("message", error)
        self.assertIn("details", error)

    def test_invalid_email_has_unified_error(self):
        response = self.create_request(
            data={
                "recipient": "not-an-email",
                "channel": "email",
                "text": "Текст",
            },
        )

        self.assertEqual(response.status_code, 400)
        error = response.get_json()["error"]
        self.assertEqual(error["code"], "validation_error")
        self.assertEqual(error["details"]["field"], "recipient")

    def test_empty_text_is_rejected(self):
        response = self.create_request(
            data={
                "recipient": "user@example.com",
                "channel": "email",
                "text": "",
            },
        )

        self.assertEqual(response.status_code, 400)
        error = response.get_json()["error"]
        self.assertEqual(error["code"], "validation_error")

    def test_empty_recipient_is_rejected(self):
        response = self.create_request(
            data={
                "recipient": "",
                "channel": "email",
                "text": "Текст",
            },
        )

        self.assertEqual(response.status_code, 400)
        error = response.get_json()["error"]
        self.assertEqual(error["code"], "validation_error")

    def test_unknown_job_returns_404(self):
        response = self.client.get("/jobs/missing-id")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.get_json()["error"]["code"],
            "not_found",
        )

    def test_list_jobs_limit_cannot_exceed_100(self):
        response = self.client.get("/jobs?limit=101")

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.get_json()["error"]["code"],
            "validation_error",
        )

    def test_same_idempotency_key_returns_same_job(self):
        first = self.create_request(key="same-key")
        second = self.create_request(key="same-key")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(
            first.get_json()["id"],
            second.get_json()["id"],
        )
        self.assertEqual(len(self.storage.jobs), 1)

    def test_repeated_request_does_not_dispatch_twice(self):
        dispatcher = self.app.config["dispatcher"]
        original_dispatch = dispatcher.dispatch
        dispatcher.dispatch = Mock(side_effect=original_dispatch)

        first = self.create_request(key="repeat-key")
        second = self.create_request(key="repeat-key")

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(dispatcher.dispatch.call_count, 1)
        self.assertEqual(len(self.storage.jobs), 1)

    def test_same_key_with_different_body_returns_422(self):
        first = self.create_request(key="conflict-key")

        second = self.create_request(
            key="conflict-key",
            data={
                "recipient": "other@example.com",
                "channel": "email",
                "text": "Другой текст",
            },
        )

        self.assertEqual(first.status_code, 201)
        self.assertEqual(second.status_code, 422)
        self.assertEqual(
            second.get_json()["error"]["code"],
            "idempotency_conflict",
        )

    def test_api_create_and_get_job_with_sqlite_storage(self):
        # Arrange
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "integration.db"
            storage = SQLiteStorage(str(db_path))
            app = self.create_test_app(storage)
            client = app.test_client()

            # Act: создаём задание через API
            response = client.post(
                "/jobs",
                json={
                    "recipient": "user@example.com",
                    "channel": "email",
                    "text": "SQLite integration test",
                },
                headers={"Idempotency-Key": "sqlite-test-key"},
            )

            # Assert: задание создано
            self.assertEqual(response.status_code, 201)
            job_id = response.get_json()["id"]

            # Act: получаем состояние и результат
            status_response = client.get(f"/jobs/{job_id}")
            result_response = client.get(
                f"/jobs/{job_id}/result"
            )

            # Assert
            self.assertEqual(status_response.status_code, 200)
            self.assertEqual(
                status_response.get_json()["status"],
                "delivered",
            )

            self.assertEqual(result_response.status_code, 200)
            self.assertIsNotNone(
                result_response.get_json()["result"]
            )

            # Проверяем, что задание действительно находится в SQLite
            new_storage = SQLiteStorage(str(db_path))
            restored = new_storage.get_job(job_id)

            self.assertIsNotNone(restored)
            self.assertEqual(restored.state, "delivered")
    def create_test_app(self, storage):
        adapter = Mock()
        adapter.send.return_value = "email-demo-001"

        return create_app(
            storage=storage,
            email_adapter=adapter,
        )


if __name__ == "__main__":
    unittest.main()


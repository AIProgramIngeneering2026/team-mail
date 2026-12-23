
import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from api import create_app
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
        with tempfile.TemporaryDirectory() as temp_dir:
            db_path = Path(temp_dir) / "integration.db"
            storage = SQLiteStorage(str(db_path))
            app = self.create_test_app(storage)
            client = app.test_client()

            response = client.post(
                "/jobs",
                json={
                    "recipient": "user@example.com",
                    "channel": "email",
                    "text": "SQLite integration test",
                },
                headers={"Idempotency-Key": "sqlite-test-key"},
            )

            self.assertEqual(response.status_code, 201)
            job_id = response.get_json()["id"]

            status_response = client.get(f"/jobs/{job_id}")
            result_response = client.get(
                f"/jobs/{job_id}/result"
            )

            self.assertEqual(status_response.status_code, 200)
            self.assertEqual(
                status_response.get_json()["status"],
                "delivered",
            )

            self.assertEqual(result_response.status_code, 200)
            self.assertIsNotNone(
                result_response.get_json()["result"]
            )

            new_storage = SQLiteStorage(str(db_path))
            restored = new_storage.get_job(job_id)

            self.assertIsNotNone(restored)
            self.assertEqual(restored.state, "delivered")

    def test_each_http_request_gets_unique_correlation_id(self):
        first = self.client.get("/health")
        second = self.client.get("/health")

        first_id = first.headers.get("X-Correlation-ID")
        second_id = second.headers.get("X-Correlation-ID")

        self.assertIsNotNone(first_id)
        self.assertIsNotNone(second_id)
        self.assertNotEqual(first_id, second_id)

    def test_correlation_id_connects_job_creation_and_status_read(self):
        logger = logging.getLogger("job_events")

        with self.assertLogs(logger, level="INFO") as captured:
            create_response = self.create_request(
                key="correlation-test-key"
            )

            self.assertEqual(create_response.status_code, 201)

            job_id = create_response.get_json()["id"]
            create_correlation_id = create_response.headers[
                "X-Correlation-ID"
            ]

            status_response = self.client.get(
                f"/jobs/{job_id}"
            )

            self.assertEqual(status_response.status_code, 200)

        status_correlation_id = status_response.headers[
            "X-Correlation-ID"
        ]

        self.assertNotEqual(
            create_correlation_id,
            status_correlation_id,
        )

        records = [
            json.loads(record.split(":", 2)[2])
            for record in captured.output
        ]

        creation_events = [
            record
            for record in records
            if record["event"] in (
                "job_started",
                "job_succeeded",
                "job_failed",
            )
        ]

        status_events = [
            record
            for record in records
            if record["event"] == "job_status_read"
        ]

        self.assertTrue(creation_events)
        self.assertTrue(status_events)

        for record in creation_events:
            self.assertEqual(record["job_id"], job_id)
            self.assertEqual(
                record["correlation_id"],
                create_correlation_id,
            )

        self.assertEqual(len(status_events), 1)
        self.assertEqual(status_events[0]["job_id"], job_id)
        self.assertEqual(
            status_events[0]["correlation_id"],
            status_correlation_id,
        )

    def test_secret_from_message_is_not_written_to_logs(self):
        secret = "ARTIFICIAL_SECRET_987654321"

        logger = logging.getLogger("job_events")

        with self.assertLogs(logger, level="INFO") as captured:
            response = self.create_request(
                key="secret-test-key",
                data={
                    "recipient": "user@example.com",
                    "channel": "email",
                    "text": secret,
                },
            )

        self.assertEqual(response.status_code, 201)

        log_output = "\n".join(captured.output)

        self.assertNotIn(secret, log_output)

    
    def test_health_live_returns_200(self):
        response = self.client.get("/health/live")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "ok")

    def test_health_ready_returns_200_when_database_is_available(self):
        response = self.client.get("/health/ready")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "ready")

    def test_health_ready_returns_503_when_database_is_unavailable(self):
        self.storage.check_connection = Mock(
            side_effect=RuntimeError("Database unavailable")
        )

        response = self.client.get("/health/ready")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json()["status"],
            "not_ready",
        )
        self.assertEqual(
            response.get_json()["reason"],
            "database_unavailable",
        )


    def create_test_app(self, storage):
        adapter = Mock()
        adapter.send.return_value = "email-demo-001"

        return create_app(
            storage=storage,
            email_adapter=adapter,
        )


if __name__ == "__main__":
    unittest.main()


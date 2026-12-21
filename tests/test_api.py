
import unittest

from api import create_app
from storage import InMemoryStorage


class ApiTests(unittest.TestCase):

    def setUp(self):
        self.storage = InMemoryStorage()
        self.app = create_app(storage=self.storage)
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

    def test_unknown_job_returns_404(self):
        response = self.client.get("/jobs/missing-id")

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.get_json()["error"]["code"],
            "not_found",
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


if __name__ == "__main__":
    unittest.main()

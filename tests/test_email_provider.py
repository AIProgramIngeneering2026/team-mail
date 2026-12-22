
import json
import time
import unittest

from email_provider import (
    EmailProviderAdapter,
    ProviderContractError,
)
from email_tool import EmailTool
from tool import TimeoutError

from fake_email_provider import FakeEmailProvider


class EmailProviderTests(unittest.TestCase):

    def make_adapter(self, url, max_retries=0,
                     attempt_timeout=1, total_timeout=3):
        return EmailProviderAdapter(
            base_url=url,
            attempt_timeout=attempt_timeout,
            total_timeout=total_timeout,
            max_retries=max_retries,
        )

    def test_successful_send(self):
        with FakeEmailProvider() as fake:
            adapter = self.make_adapter(fake.url)

            result = adapter.send(
                "user@example.com",
                "Hello",
            )

            self.assertEqual(result, "fake-123")
            self.assertEqual(len(fake.requests), 1)
            self.assertEqual(fake.requests[0]["path"], "/send")

            body = json.loads(fake.requests[0]["body"])
            self.assertEqual(
                body["recipient"],
                "user@example.com",
            )

            self.assertIn(
                "Idempotency-Key",
                fake.requests[0]["headers"],
            )

    def test_wrong_http_status(self):
        response = {
            "status": 400,
            "content_type": "application/json",
            "body": {"error": "bad request"},
        }

        with FakeEmailProvider([response]) as fake:
            adapter = self.make_adapter(fake.url)

            with self.assertRaises(ProviderContractError):
                adapter.send("user@example.com", "Hello")

            self.assertEqual(len(fake.requests), 1)

    def test_wrong_content_type(self):
        response = {
            "status": 202,
            "content_type": "text/plain",
            "body": {"message_id": "fake-123"},
        }

        with FakeEmailProvider([response]) as fake:
            adapter = self.make_adapter(fake.url)

            with self.assertRaises(ProviderContractError):
                adapter.send("user@example.com", "Hello")

    def test_invalid_json(self):
        response = {
            "status": 202,
            "content_type": "application/json",
            "body": "not-json",
        }

        with FakeEmailProvider([response]) as fake:
            adapter = self.make_adapter(fake.url)

            with self.assertRaises(ProviderContractError):
                adapter.send("user@example.com", "Hello")

    def test_missing_message_id_fails_in_project(self):
        response = {
            "status": 202,
            "content_type": "application/json",
            "body": {"status": "accepted"},
        }

        with FakeEmailProvider([response]) as fake:
            tool = EmailTool(
                adapter=self.make_adapter(fake.url)
            )

            result = tool.send(
                "user@example.com",
                "Hello",
            )

            self.assertFalse(result.ok)
            self.assertEqual(
                result.reason,
                "provider_contract_error",
            )

    def test_retry_after_temporary_503(self):
        responses = [
            {
                "status": 503,
                "body": {"error": "temporary"},
            },
            {
                "status": 202,
                "body": {"message_id": "success-123"},
            },
        ]

        with FakeEmailProvider(responses) as fake:
            adapter = self.make_adapter(
                fake.url,
                max_retries=1,
            )

            result = adapter.send(
                "user@example.com",
                "Hello",
            )

            self.assertEqual(result, "success-123")
            self.assertEqual(len(fake.requests), 2)

            first_key = fake.requests[0]["headers"][
                "Idempotency-Key"
            ]
            second_key = fake.requests[1]["headers"][
                "Idempotency-Key"
            ]

            self.assertEqual(first_key, second_key)

    def test_no_retry_after_400(self):
        response = {
            "status": 400,
            "body": {"error": "bad request"},
        }

        with FakeEmailProvider([response]) as fake:
            adapter = self.make_adapter(
                fake.url,
                max_retries=2,
            )

            with self.assertRaises(ProviderContractError):
                adapter.send("user@example.com", "Hello")

            self.assertEqual(len(fake.requests), 1)

    def test_attempt_timeout(self):
        response = {
            "status": 202,
            "delay": 0.3,
            "body": {"message_id": "too-late"},
        }

        with FakeEmailProvider([response]) as fake:
            adapter = self.make_adapter(
                fake.url,
                attempt_timeout=0.1,
                total_timeout=1,
            )

            with self.assertRaises(TimeoutError):
                adapter.send("user@example.com", "Hello")

    def test_total_timeout(self):
        responses = [
            {
                "status": 503,
                "delay": 0.15,
                "body": {"error": "temporary"},
            },
            {
                "status": 503,
                "delay": 0.15,
                "body": {"error": "temporary"},
            },
        ]

        with FakeEmailProvider(responses) as fake:
            adapter = self.make_adapter(
                fake.url,
                attempt_timeout=0.2,
                total_timeout=0.25,
                max_retries=3,
            )

            started = time.monotonic()

            with self.assertRaises(TimeoutError):
                adapter.send("user@example.com", "Hello")

            elapsed = time.monotonic() - started
            self.assertLess(elapsed, 0.6)


if __name__ == "__main__":
    unittest.main()


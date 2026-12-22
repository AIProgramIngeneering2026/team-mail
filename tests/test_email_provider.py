
import json
import unittest

from email_provider import (
    EmailProviderAdapter,
    ProviderContractError,
)
from email_tool import EmailTool
from tests.fake_email_provider import FakeEmailProvider
from tool import TimeoutError as AdapterTimeoutError, UnavailableError

class EmailProviderTests(unittest.TestCase):

    def make_adapter(self, url):
        return EmailProviderAdapter(
            base_url=url,
            attempt_timeout=1,
            total_timeout=3,
            max_retries=0,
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
            self.assertEqual(
                fake.requests[0]["path"], "/send"
            )

            body = json.loads(fake.requests[0]["body"])
            self.assertEqual(body["recipient"], "user@example.com")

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


if __name__ == "__main__":
    unittest.main()


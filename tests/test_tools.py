import unittest

from team_mail.email_tool import EmailTool
from team_mail.telegram_tool import TelegramTool
from team_mail.tool import ValidationError


class ToolTests(unittest.TestCase):

    def setUp(self):
        self.email = EmailTool()
        self.telegram = TelegramTool()

    def test_email_accepts_valid_parameters(self):
        self.email.validate("user@example.com", "Привет")

    def test_email_rejects_invalid_address(self):
        with self.assertRaises(ValidationError) as error:
            self.email.validate("wrong-address", "Привет")

        self.assertEqual(error.exception.field, "recipient")

    def test_email_rejects_long_text(self):
        with self.assertRaises(ValidationError) as error:
            self.email.validate("user@example.com", "А" * 10001)

        self.assertEqual(error.exception.field, "text")

    def test_telegram_accepts_valid_parameters(self):
        self.telegram.validate("123456789", "Привет")

    def test_telegram_rejects_empty_recipient(self):
        with self.assertRaises(ValidationError) as error:
            self.telegram.validate("", "Привет")

        self.assertEqual(error.exception.field, "recipient")

    def test_telegram_rejects_long_text(self):
        with self.assertRaises(ValidationError) as error:
            self.telegram.validate("123456789", "А" * 4097)

        self.assertEqual(error.exception.field, "text")


if __name__ == "__main__":
    unittest.main()

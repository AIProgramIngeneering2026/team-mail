import unittest

from team_mail.dispatcher import Dispatcher
from team_mail.registry import Registry, UnknownOperationError
from team_mail.tool import (
    ToolResult,
    ValidationError,
    TimeoutError,
)


class FakeTool:
    name = "fake"

    def __init__(self, should_fail=False):
        self.should_fail = should_fail

    def validate(self, recipient, text):
        if not recipient:
            raise ValidationError("recipient", "Получатель обязателен")

    def send(self, recipient, text):
        if self.should_fail:
            raise TimeoutError("Время ожидания истекло")

        return ToolResult(
            ok=True,
            provider_message_id="test-001",
        )


class DispatcherTests(unittest.TestCase):

    def setUp(self):
        self.registry = Registry()
        self.tool = FakeTool()
        self.registry.register(self.tool)
        self.dispatcher = Dispatcher(self.registry)

    def test_unknown_operation(self):
        with self.assertRaises(UnknownOperationError):
            self.dispatcher.dispatch(
                "unknown", "user@example.com", "Привет"
            )

    def test_invalid_parameters(self):
        with self.assertRaises(ValidationError) as error:
            self.dispatcher.dispatch("fake", "", "Привет")

        self.assertEqual(error.exception.field, "recipient")

    def test_successful_dispatch(self):
        job = self.dispatcher.dispatch(
            "fake", "user@example.com", "Привет"
        )

        self.assertEqual(job.state, "delivered")

    def test_tool_timeout(self):
        registry = Registry()
        registry.register(FakeTool(should_fail=True))
        dispatcher = Dispatcher(registry)

        job = dispatcher.dispatch(
            "fake", "user@example.com", "Привет"
        )

        self.assertEqual(job.state, "failed")


if __name__ == "__main__":
    unittest.main()

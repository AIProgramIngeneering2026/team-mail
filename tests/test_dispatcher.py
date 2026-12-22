
import unittest

from dispatcher import Dispatcher
from registry import Registry, UnknownOperationError
from tool import (
    ToolResult,
    ValidationError,
    TimeoutError,
    UnavailableError,
)


class FakeTool:
    name = "fake"

    def __init__(self, mode="success"):
        self.mode = mode
        self.send_calls = 0

    def validate(self, recipient, text):
        if not recipient:
            raise ValidationError(
                "recipient",
                "Получатель обязателен",
            )

    def send(self, recipient, text):
        self.send_calls += 1

        if self.mode == "timeout":
            raise TimeoutError("Время ожидания истекло")

        if self.mode == "unavailable":
            raise UnavailableError("Провайдер недоступен")

        if self.mode == "unexpected":
            raise RuntimeError("Внутренняя ошибка")

        if self.mode == "failure":
            return ToolResult(
                ok=False,
                reason="provider_rejected",
            )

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

    def test_unknown_operation_raises_error(self):
        with self.assertRaises(UnknownOperationError):
            self.dispatcher.dispatch(
                "unknown",
                "user@example.com",
                "Привет",
            )

    def test_invalid_parameters_raise_validation_error(self):
        with self.assertRaises(ValidationError) as error:
            self.dispatcher.dispatch(
                "fake",
                "",
                "Привет",
            )

        self.assertEqual(error.exception.field, "recipient")
        self.assertEqual(self.tool.send_calls, 0)

    def test_successful_dispatch_returns_delivered_job(self):
        job = self.dispatcher.dispatch(
            "fake",
            "user@example.com",
            "Привет",
        )

        self.assertEqual(job.state, "delivered")
        self.assertEqual(
            job.result,
            {"provider_message_id": "test-001"},
        )
        self.assertIsNone(job.reason)
        self.assertEqual(self.tool.send_calls, 1)

    def test_tool_timeout_returns_failed_job(self):
        registry = Registry()
        tool = FakeTool(mode="timeout")
        registry.register(tool)
        dispatcher = Dispatcher(registry)

        job = dispatcher.dispatch(
            "fake",
            "user@example.com",
            "Привет",
        )

        self.assertEqual(job.state, "failed")
        self.assertEqual(job.reason, "timeout")

    def test_unavailable_tool_returns_failed_job(self):
        registry = Registry()
        registry.register(FakeTool(mode="unavailable"))
        dispatcher = Dispatcher(registry)

        job = dispatcher.dispatch(
            "fake",
            "user@example.com",
            "Привет",
        )

        self.assertEqual(job.state, "failed")
        self.assertEqual(job.reason, "provider_unavailable")

    def test_unexpected_tool_error_returns_failed_job(self):
        registry = Registry()
        registry.register(FakeTool(mode="unexpected"))
        dispatcher = Dispatcher(registry)

        job = dispatcher.dispatch(
            "fake",
            "user@example.com",
            "Привет",
        )

        self.assertEqual(job.state, "failed")
        self.assertEqual(job.reason, "internal_error")

    def test_unsuccessful_tool_result_returns_failed_job(self):
        registry = Registry()
        registry.register(FakeTool(mode="failure"))
        dispatcher = Dispatcher(registry)

        job = dispatcher.dispatch(
            "fake",
            "user@example.com",
            "Привет",
        )

        self.assertEqual(job.state, "failed")
        self.assertEqual(job.reason, "provider_rejected")
        self.assertIsNone(job.result)


if __name__ == "__main__":
    unittest.main()


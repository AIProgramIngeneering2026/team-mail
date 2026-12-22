
import json
import unittest
from unittest.mock import patch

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

    def test_successful_dispatch_logs_started_and_succeeded(self):
        with patch("dispatcher.logger") as logger:
            job = self.dispatcher.dispatch(
                "fake",
                "user@example.com",
                "СЕКРЕТНЫЙ_ТЕКСТ",
            )

        self.assertEqual(job.state, "delivered")
        self.assertEqual(logger.log.call_count, 2)

        events = [
            json.loads(call.args[1])
            for call in logger.log.call_args_list
        ]

        self.assertEqual(
            [event["event"] for event in events],
            ["job_started", "job_succeeded"],
        )

        self.assertEqual(events[0]["job_id"], job.id)
        self.assertEqual(events[1]["job_id"], job.id)
        self.assertEqual(events[0]["operation"], "fake")
        self.assertEqual(events[1]["outcome"], "delivered")

        self.assertNotIn(
            "СЕКРЕТНЫЙ_ТЕКСТ",
            str(events),
        )
        self.assertNotIn(
            "user@example.com",
            str(events),
        )

    def test_failed_dispatch_logs_error_code(self):
        registry = Registry()
        registry.register(FakeTool(mode="timeout"))
        dispatcher = Dispatcher(registry)

        with patch("dispatcher.logger") as logger:
            job = dispatcher.dispatch(
                "fake",
                "user@example.com",
                "Привет",
            )

        self.assertEqual(job.state, "failed")
        self.assertEqual(logger.log.call_count, 2)

        events = [
            json.loads(call.args[1])
            for call in logger.log.call_args_list
        ]

        self.assertEqual(
            [event["event"] for event in events],
            ["job_started", "job_failed"],
        )

        self.assertEqual(events[1]["error_code"], "timeout")
        self.assertEqual(events[1]["job_id"], job.id)
        self.assertEqual(events[1]["level"], "WARNING")

    def test_unavailable_provider_logs_failure_and_correlation_id(self):
        registry = Registry()
        registry.register(FakeTool(mode="unavailable"))
        dispatcher = Dispatcher(registry)

        correlation_id = "test-correlation-123"
        recipient = "secret@example.com"
        message = "СЕКРЕТНОЕ_СООБЩЕНИЕ"

        with patch("dispatcher.logger") as logger:
            job = dispatcher.dispatch(
                "fake",
                recipient,
                message,
                correlation_id=correlation_id,
            )

        self.assertEqual(job.state, "failed")
        self.assertEqual(job.reason, "provider_unavailable")
        self.assertEqual(logger.log.call_count, 2)

        events = [
            json.loads(call.args[1])
            for call in logger.log.call_args_list
        ]

        self.assertEqual(
            [event["event"] for event in events],
            ["job_started", "job_failed"],
        )

        failed_event = events[1]

        self.assertEqual(
            failed_event["error_code"],
            "provider_unavailable",
        )
        self.assertEqual(
            failed_event["outcome"],
            "failed",
        )
        self.assertEqual(
            failed_event["job_id"],
            job.id,
        )
        self.assertEqual(
            failed_event["correlation_id"],
            correlation_id,
        )

        for event in events:
            self.assertEqual(
                event["correlation_id"],
                correlation_id,
            )

        self.assertNotIn(recipient, str(events))
        self.assertNotIn(message, str(events))


if __name__ == "__main__":
    unittest.main()




import unittest

from job import Job, InvalidTransitionError


class JobTests(unittest.TestCase):

    def test_normal_successful_path(self):
        job = Job.create()

        self.assertEqual(job.state, "accepted")

        job.transition("start")
        self.assertEqual(job.state, "sending")

        job.transition("finish")
        self.assertEqual(job.state, "delivered")

    def test_valid_transitions_return_expected_states(self):
        # Arrange: все разрешённые переходы и подготовка начальных состояний
        cases = [
            ([], "start", "sending"),
            ([("start",)], "finish", "delivered"),
            ([("start",)], "fail", "failed"),
            ([], "cancel", "cancelled"),
            ([("start",)], "cancel", "cancelled"),
            ([("start",), ("fail",)], "retry", "accepted"),
            ([("start",)], "restart", "failed"),
        ]

        # Act / Assert
        for history, command, expected_state in cases:
            with self.subTest(command=command, history=history):
                job = Job.create()

                for previous_command in history:
                    job.transition(previous_command[0])

                result = job.transition(command)

                self.assertEqual(result, expected_state)
                self.assertEqual(job.state, expected_state)

    def test_z1_two_tools_cannot_start(self):
        job = Job.create()
        job.transition("start")

        with self.assertRaises(InvalidTransitionError):
            job.transition("start")

        self.assertEqual(job.state, "sending")

    def test_z2_restart_finishes_sending_state(self):
        job = Job.create()
        job.transition("start")
        job.transition("restart")

        self.assertEqual(job.state, "failed")

    def test_z3_cancelled_job_cannot_become_delivered(self):
        job = Job.create()
        job.transition("start")
        job.transition("cancel")

        with self.assertRaises(InvalidTransitionError):
            job.transition("finish")

        self.assertEqual(job.state, "cancelled")

    def test_z4_failed_job_cannot_become_delivered(self):
        job = Job.create()
        job.transition("start")
        job.transition("fail")

        with self.assertRaises(InvalidTransitionError):
            job.transition("finish")

        self.assertEqual(job.state, "failed")

    def test_z5_cannot_finish_without_start(self):
        job = Job.create()

        with self.assertRaises(InvalidTransitionError):
            job.transition("finish")

        self.assertEqual(job.state, "accepted")

    def test_z6_delivered_job_cannot_start_again(self):
        job = Job.create()
        job.transition("start")
        job.transition("finish")

        with self.assertRaises(InvalidTransitionError):
            job.transition("start")

        self.assertEqual(job.state, "delivered")

    def test_invalid_transition_does_not_change_history(self):
        job = Job.create()
        original_history = list(job.history)

        with self.assertRaises(InvalidTransitionError):
            job.transition("finish")

        self.assertEqual(job.history, original_history)

    def test_invalid_transition_error_contains_state_and_command(self):
        job = Job.create()

        with self.assertRaises(InvalidTransitionError) as context:
            job.transition("finish")

        self.assertEqual(context.exception.current_state, "accepted")
        self.assertEqual(context.exception.command, "finish")
        self.assertEqual(
            context.exception.code,
            "invalid_transition",
        )


if __name__ == "__main__":
    unittest.main()


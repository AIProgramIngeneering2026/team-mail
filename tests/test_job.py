import unittest

from team_mail.job import Job, InvalidTransitionError


class JobTests(unittest.TestCase):

    def test_normal_successful_path(self):
        job = Job.create()

        self.assertEqual(job.state, "accepted")

        job.transition("start")
        self.assertEqual(job.state, "sending")

        job.transition("finish")
        self.assertEqual(job.state, "delivered")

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


if __name__ == "__main__":
    unittest.main()

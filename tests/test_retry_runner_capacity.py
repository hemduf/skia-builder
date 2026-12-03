import importlib.util
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "retry_runner_capacity", REPO_ROOT / "tools" / "retry_runner_capacity.py"
)
retry = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(retry)

NOT_ACQUIRED = ("The job was not acquired by Runner of type hosted even after multiple "
                "attempts")


def run(conclusion="failure", attempt=1, status="completed"):
    return {"id": 1, "status": status, "conclusion": conclusion, "run_attempt": attempt}


def job(job_id, conclusion, name=None):
    return {"id": job_id, "name": name or f"job {job_id}", "conclusion": conclusion}


class RerunDecisionTests(unittest.TestCase):
    def decide(self, run_data, jobs, annotations=None, max_attempts=12):
        return retry.rerun_decision(run_data, jobs, annotations or {}, max_attempts)

    def test_reruns_when_every_unsuccessful_job_lacked_a_runner(self):
        jobs = [job(1, "success"), job(2, "cancelled"), job(3, "cancelled"), job(4, "skipped")]
        annotations = {2: [NOT_ACQUIRED], 3: ["capacity note", NOT_ACQUIRED]}
        rerun, reason = self.decide(run(), jobs, annotations)
        self.assertTrue(rerun)
        self.assertIn("job 2, job 3", reason)

    def test_leaves_genuine_failures_alone(self):
        jobs = [job(1, "failure"), job(2, "cancelled")]
        self.assertFalse(self.decide(run(), jobs, {2: [NOT_ACQUIRED]})[0])

    def test_leaves_manual_cancellations_alone(self):
        jobs = [job(1, "cancelled")]
        self.assertFalse(self.decide(run("cancelled"), jobs, {1: ["The operation was canceled."]})[0])

    def test_stops_at_the_attempt_limit(self):
        jobs = [job(1, "cancelled")]
        rerun, reason = self.decide(run(attempt=12), jobs, {1: [NOT_ACQUIRED]}, max_attempts=12)
        self.assertFalse(rerun)
        self.assertIn("limit", reason)

    def test_ignores_successful_and_running_runs(self):
        self.assertFalse(self.decide(run("success"), [job(1, "success")])[0])
        self.assertFalse(self.decide(run(None, status="in_progress"), [job(1, None)])[0])


class NewestRunTests(unittest.TestCase):
    def test_only_the_newest_run_is_considered(self):
        runs = [
            {"id": 1, "created_at": "2026-11-17T17:20:06Z"},
            {"id": 3, "created_at": "2026-12-03T10:47:36Z"},
            {"id": 2, "created_at": "2026-11-20T09:00:00Z"},
        ]
        self.assertEqual(3, retry.newest_run(runs)["id"])
        self.assertIsNone(retry.newest_run([]))


if __name__ == "__main__":
    unittest.main()

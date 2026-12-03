"""Re-run Build Skia jobs that GitHub cancelled because no hosted runner took them.

Hosted macOS arm64 runners are capacity-limited. A queued job that no runner
acquires ends "cancelled" with the annotation "The job was not acquired by
Runner of type hosted even after multiple attempts". Such a run is retried with
"Re-run failed jobs", which only rebuilds the jobs that did not succeed.

A run is retried only when every unsuccessful job was cancelled for that
reason, so genuine build failures and manual cancellations are left alone, and
only while its attempt count stays under a bound. Only the newest Build Skia
run is considered: once a newer build is dispatched, older ones are superseded.
"""

import argparse
import datetime
import json
import subprocess
import sys


RUNNER_NOT_ACQUIRED = "was not acquired by Runner"
FINISHED_OK = {"success", "skipped", "neutral"}


def gh_api(path):
    result = subprocess.run(
        ["gh", "api", "--paginate", "--slurp", path],
        check=True, capture_output=True, text=True,
    )
    return json.loads(result.stdout)


def rerun_decision(run, jobs, annotations, max_attempts):
    """Return (rerun, reason) for one completed run.

    jobs are the run's latest-attempt jobs; annotations maps a job id to the
    annotation messages of its check run.
    """
    if run["status"] != "completed":
        return False, "still running"
    if run["conclusion"] == "success":
        return False, "succeeded"
    if run["run_attempt"] >= max_attempts:
        return False, f"attempt {run['run_attempt']} reached the limit of {max_attempts}"
    unfinished = [job for job in jobs if job.get("conclusion") not in FINISHED_OK]
    if not unfinished:
        return False, "no unsuccessful job"
    for job in unfinished:
        if job.get("conclusion") != "cancelled":
            return False, f"{job['name']} ended {job.get('conclusion')}"
        if not any(RUNNER_NOT_ACQUIRED in message for message in annotations.get(job["id"], [])):
            return False, f"{job['name']} was cancelled for another reason"
    names = ", ".join(job["name"] for job in unfinished)
    return True, f"no runner acquired: {names}"


def newest_run(runs):
    """The most recently created run, whatever its state, or None."""
    return max(runs, key=lambda item: item["created_at"], default=None)


def recent_runs(repo, workflow, lookback_hours):
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=lookback_hours)
    pages = gh_api(
        f"repos/{repo}/actions/workflows/{workflow}/runs"
        f"?per_page=50&created=>={since:%Y-%m-%dT%H:%M:%SZ}"
    )
    return [run for page in pages for run in page["workflow_runs"]]


def run_jobs(repo, run_id):
    pages = gh_api(f"repos/{repo}/actions/runs/{run_id}/jobs?filter=latest&per_page=100")
    return [job for page in pages for job in page["jobs"]]


def job_annotations(repo, jobs):
    annotations = {}
    for job in jobs:
        if job.get("conclusion") == "cancelled":
            pages = gh_api(f"repos/{repo}/check-runs/{job['id']}/annotations?per_page=100")
            annotations[job["id"]] = [item["message"] for page in pages for item in page]
    return annotations


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--workflow", default="build-skia.yml")
    parser.add_argument("--max-attempts", type=int, default=12)
    parser.add_argument("--lookback-hours", type=int, default=48)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    run = newest_run(recent_runs(args.repo, args.workflow, args.lookback_hours))
    if run is None:
        print(f"no {args.workflow} run in the last {args.lookback_hours} hours")
        return 0
    jobs = run_jobs(args.repo, run["id"]) if run["status"] == "completed" else []
    rerun, reason = rerun_decision(run, jobs, job_annotations(args.repo, jobs), args.max_attempts)
    print(f"run {run['id']} attempt {run['run_attempt']}: {'rerun' if rerun else 'skip'} ({reason})")
    if rerun and not args.dry_run:
        subprocess.run(["gh", "run", "rerun", str(run["id"]), "--failed", "--repo", args.repo], check=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

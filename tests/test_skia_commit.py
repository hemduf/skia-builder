import importlib.util
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_skia_commit", REPO_ROOT / "build-skia.py")
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)


def git(directory, *args):
    command = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args]
    return subprocess.run(command, cwd=directory, check=True, capture_output=True, text=True).stdout.strip()


class SkiaCommitTests(unittest.TestCase):
    """-commit builds one commit, also when the branch has moved past it."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.origin = Path(temporary.name, "origin")
        self.checkout = Path(temporary.name, "skia")
        self.origin.mkdir()
        git(self.origin, "init", "-q", "-b", "chrome/m158")
        git(self.origin, "config", "uploadpack.allowReachableSHA1InWant", "true")
        self.commits = []
        for name in ("first", "second"):
            (self.origin / "file").write_text(name)
            git(self.origin, "add", "file")
            git(self.origin, "commit", "-q", "-m", name)
            self.commits.append(git(self.origin, "rev-parse", "HEAD"))
        subprocess.run(["git", "clone", "-q", "--depth", "1", self.origin.as_uri(), str(self.checkout)], check=True)

    def check_out(self, commit):
        builder = build_skia.SkiaBuildScript()
        builder.branch, builder.commit, builder.shallow_clone = "chrome/m158", commit, True
        with mock.patch.object(build_skia, "SKIA_SRC_DIR", self.checkout), redirect_stdout(StringIO()):
            builder.checkout_skia_commit()
        return git(self.checkout, "rev-parse", "HEAD")

    def test_the_head_of_the_branch_stays_without_a_commit(self):
        self.assertEqual(self.check_out(None), self.commits[1])

    def test_an_older_commit_of_the_branch_is_checked_out(self):
        self.assertEqual(self.check_out(self.commits[0]), self.commits[0])
        self.assertEqual((self.checkout / "file").read_text(), "first")

    def test_an_unknown_commit_stops_the_build(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.check_out("0" * 40)

    def test_the_command_line_takes_a_full_commit_only(self):
        builder = build_skia.SkiaBuildScript()
        with mock.patch.object(sys, "argv", ["build-skia.py", "linux", "-commit", self.commits[0]]):
            builder.parse_arguments()
        self.assertEqual(builder.commit, self.commits[0])
        for commit in ("3b4e5264", "chrome/m158", self.commits[0].upper() + "x"):
            with self.subTest(commit=commit), redirect_stderr(StringIO()), self.assertRaises(SystemExit), \
                    mock.patch.object(sys, "argv", ["build-skia.py", "linux", "-commit", commit]):
                build_skia.SkiaBuildScript().parse_arguments()

    def test_every_job_builds_the_commit_that_the_plan_selected(self):
        workflow = (REPO_ROOT / ".github" / "workflows" / "build-skia.yml").read_text()
        self.assertIn("-commit ${{ needs.plan.outputs.skia_commit }}", workflow)


if __name__ == "__main__":
    unittest.main()

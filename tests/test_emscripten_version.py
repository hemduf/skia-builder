import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_skia_emscripten_version", REPO_ROOT / "build-skia.py"
)
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)


def make_builder(platform, version=build_skia.DEFAULT_EMSCRIPTEN_VERSION):
    builder = build_skia.SkiaBuildScript()
    builder.platform = platform
    builder.variant = "gpu"
    builder.config = "Release"
    builder.target = "device"
    builder.crt = "MT"
    builder.archs = ["wasm32"] if platform == "wasm" else ["x64"]
    builder.emscripten_version = version
    return builder


class EmscriptenVersionTests(unittest.TestCase):
    def gn_args(self, platform):
        builder = make_builder(platform)
        captured = {}

        def run(command, *args, **kwargs):
            if command[0] == "./bin/gn":
                captured["args"] = command[-1].removeprefix("--args=")
                return subprocess.CompletedProcess(command, 0)
            raise AssertionError(f"unexpected command {command}")

        with mock.patch.object(build_skia.subprocess, "run", side_effect=run), \
             contextlib.redirect_stdout(io.StringIO()):
            builder.generate_gn_args(builder.archs[0])
        return captured["args"]

    def test_wasm_builds_with_the_pinned_emsdk_instead_of_skias(self):
        gn_args = self.gn_args("wasm")
        expected = f'skia_emsdk_dir = "{build_skia.EMSDK_DIR.as_posix()}"'
        self.assertEqual(gn_args.count("skia_emsdk_dir"), 1, gn_args)
        self.assertIn(expected, gn_args)

    def test_other_platforms_do_not_receive_an_emsdk(self):
        self.assertNotIn("skia_emsdk_dir", self.gn_args("linux"))

    def test_fresh_emsdk_is_cloned_at_the_release_tag_then_activated(self):
        builder = make_builder("wasm", "7.0.1")
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(build_skia, "EMSDK_DIR", Path(directory) / "emsdk"):
            commands = builder.emsdk_commands()
            emsdk = str(Path(directory) / "emsdk" / "emsdk.py")
        self.assertEqual(commands[0][:5], ["git", "clone", "--depth", "1", "--branch"])
        self.assertEqual(commands[0][5], "7.0.1")
        self.assertEqual(commands[1:], [
            [sys.executable, emsdk, "install", "7.0.1"],
            [sys.executable, emsdk, "activate", "7.0.1"],
        ])

    def test_existing_emsdk_moves_to_the_requested_release(self):
        builder = make_builder("wasm", "7.0.1")
        with tempfile.TemporaryDirectory() as directory:
            emsdk_dir = Path(directory) / "emsdk"
            emsdk_dir.mkdir()
            (emsdk_dir / "emsdk.py").write_text("")
            with mock.patch.object(build_skia, "EMSDK_DIR", emsdk_dir):
                commands = builder.emsdk_commands()
        self.assertEqual(commands[0][-3:], ["origin", "tag", "7.0.1"])
        self.assertEqual(commands[1][-2:], ["--detach", "7.0.1"])
        self.assertEqual([command[-2:] for command in commands[2:]],
                         [["install", "7.0.1"], ["activate", "7.0.1"]])

    def test_setup_is_a_no_op_outside_wasm(self):
        with mock.patch.object(build_skia.subprocess, "run") as run:
            make_builder("linux").setup_emsdk()
        run.assert_not_called()

    def test_archive_records_the_emscripten_release(self):
        builder = make_builder("wasm", "7.0.1")
        with tempfile.TemporaryDirectory() as directory, \
             mock.patch.object(build_skia, "BASE_DIR", Path(directory)), \
             contextlib.redirect_stdout(io.StringIO()):
            builder.write_gn_args_summary()
            package = Path(directory) / "wasm-gpu"
            self.assertEqual((package / build_skia.EMSCRIPTEN_VERSION_FILE).read_text(), "7.0.1\n")
            self.assertIn('emscripten_version = "7.0.1"', (package / "gn_args.txt").read_text())

    def test_command_line_rejects_a_version_that_is_not_a_release(self):
        builder = build_skia.SkiaBuildScript()
        with mock.patch.object(sys, "argv", ["build-skia.py", "wasm", "-emscripten-version", "latest"]), \
             contextlib.redirect_stderr(io.StringIO()), \
             self.assertRaises(SystemExit):
            builder.parse_arguments()

    def test_command_line_accepts_an_explicit_release(self):
        builder = build_skia.SkiaBuildScript()
        with mock.patch.object(sys, "argv", ["build-skia.py", "wasm", "-emscripten-version", "6.0.10"]):
            builder.parse_arguments()
        self.assertEqual(builder.emscripten_version, "6.0.10")


if __name__ == "__main__":
    unittest.main()

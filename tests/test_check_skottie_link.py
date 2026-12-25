import importlib.util
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = load("check_skottie_link", "tools/check_skottie_link.py")
build_skia = load("build_skia_jsonreader", "build-skia.py")

DOM = "_ZN6skjson3DOMC1EPKcm"
FIND = "_ZNK6skjson11ObjectValue4findEPKc"


class PackageTests(unittest.TestCase):
    def test_every_platform_ships_the_reader_beside_skottie(self):
        for platform in check.PLATFORMS:
            with self.subTest(platform=platform):
                libraries = build_skia.LIBS[platform]
                self.assertIn(check.library_name(platform, "skottie"), libraries)
                self.assertIn(check.library_name(platform, "jsonreader"), libraries)

    def test_the_header_of_the_reader_is_packaged(self):
        self.assertIn("modules/jsonreader", build_skia.PACKAGE_DIRS)


class ReaderProblemsTests(unittest.TestCase):
    def test_the_reader_defines_what_skottie_calls(self):
        skottie = ({"_ZN7skottie9AnimationD1Ev"}, {DOM, FIND, "memcpy"})
        self.assertEqual(check.reader_problems(skottie, ({DOM, FIND}, {"strtof"})), [])

    def test_a_missing_symbol_is_named(self):
        self.assertEqual(check.reader_problems((set(), {DOM, FIND}), ({DOM}, set())),
                         [f"undefined: {FIND}"])

    def test_a_reader_without_dom_is_refused(self):
        problems = check.reader_problems((set(), set()), ({FIND}, set()))
        self.assertEqual(problems, ["the reader does not define skjson::DOM::DOM"])

    def test_a_template_that_skottie_defines_itself_is_not_missing(self):
        template = "_ZNSt3__16vectorIN6skjson5ValueEE8__appendEm"
        self.assertEqual(check.reader_problems(({template}, {template}), ({DOM}, set())), [])

    def test_dom_is_recognised_in_every_name_mangling(self):
        for name in (DOM, "_" + DOM, "_ZN6skjson3DOMC2EPKcm", "??0DOM@skjson@@QEAA@PEBD_K@Z"):
            with self.subTest(name=name):
                self.assertEqual(check.reader_problems((set(), {name}), ({name}, set())), [])


class CommandTests(unittest.TestCase):
    def commands(self, platform, directory, crt="MT"):
        with tempfile.TemporaryDirectory() as temporary:
            libraries = Path(temporary, *directory)
            libraries.mkdir(parents=True)
            for name in build_skia.LIBS[platform]:
                (libraries / name).touch()
            build, _ = check.commands(platform, libraries, "arm64", Path("include"), crt, Path("out"))
            return [str(part) for part in build]

    def test_the_reader_follows_skottie_on_the_link_line(self):
        for platform in ("mac", "linux", "wasm", "win"):
            with self.subTest(platform=platform):
                names = [Path(part).name for part in self.commands(platform, ("Release", "x64"))]
                skottie = names.index(check.library_name(platform, "skottie"))
                self.assertEqual(names[skottie + 1], check.library_name(platform, "jsonreader"))
                self.assertIn(check.library_name(platform, "skia"), names)

    def test_windows_uses_the_configuration_and_the_runtime_of_the_package(self):
        debug = self.commands("win", ("Debug", "x64"), "MD")
        self.assertIn("/MDd", debug)
        self.assertIn("/DSK_DEBUG", debug)
        release = self.commands("win", ("Release", "x64"), "MT")
        self.assertIn("/MT", release)
        self.assertIn("/DSK_RELEASE", release)


class CheckTests(unittest.TestCase):
    """The whole check, with stand-ins for the symbol tool and the compiler."""

    def run_check(self, files, symbols, runs=True, header=True):
        with tempfile.TemporaryDirectory() as temporary:
            libraries = Path(temporary, "Release", "x64")
            libraries.mkdir(parents=True)
            for name in files:
                (libraries / name).touch()
            include = Path(temporary, "include")
            if header:
                (include / check.HEADER).parent.mkdir(parents=True)
                (include / check.HEADER).touch()
            def read_symbols(nm, library, arch):
                if isinstance(symbols, Exception):
                    raise symbols
                return symbols[library.name]
            out = StringIO()
            with mock.patch.object(check, "find_nm", return_value="nm"), \
                    mock.patch.object(check, "symbols", side_effect=read_symbols), \
                    mock.patch.object(check, "can_run", return_value=runs), \
                    mock.patch.object(check, "run") as run, \
                    redirect_stdout(out), redirect_stderr(out):
                run.side_effect = self.run_effect
                failures = check.check("linux", Path(temporary), include)
            return failures, out.getvalue(), run.call_count

    run_effect = None
    COMPLETE = {"libskottie.a": (set(), {DOM}), "libjsonreader.a": ({DOM}, set())}

    def test_a_complete_package_is_built_and_run(self):
        failures, out, runs = self.run_check(self.COMPLETE, self.COMPLETE)
        self.assertEqual((failures, runs), (0, 2), out)
        self.assertIn("links and runs", out)

    def test_another_architecture_gets_the_symbol_check_only(self):
        failures, out, runs = self.run_check(self.COMPLETE, self.COMPLETE, runs=False)
        self.assertEqual((failures, runs), (0, 0), out)
        self.assertIn("not linked", out)

    def test_a_package_without_the_reader_fails(self):
        failures, out, runs = self.run_check(["libskottie.a"], self.COMPLETE)
        self.assertEqual((failures, runs), (1, 0), out)
        self.assertIn("no libjsonreader.a", out)

    def test_a_package_without_skottie_fails(self):
        self.assertEqual(self.run_check(["libskia.a"], self.COMPLETE)[0], 1)

    def test_a_package_without_the_header_of_the_reader_fails(self):
        failures, out, _ = self.run_check(self.COMPLETE, self.COMPLETE, header=False)
        self.assertEqual(failures, 1, out)
        self.assertIn("no modules/jsonreader/SkJSONReader.h", out)

    def test_a_symbol_tool_that_fails_says_why(self):
        error = check.subprocess.CalledProcessError(1, "nm", stderr="no such architecture")
        failures, out, runs = self.run_check(self.COMPLETE, error)
        self.assertEqual((failures, runs), (1, 0), out)
        self.assertIn("no such architecture", out)

    def test_xcode_without_llvm_nm_leaves_the_tool_on_path(self):
        missing = check.subprocess.CompletedProcess([], 72, stdout="", stderr="")
        with mock.patch.object(check.sys, "platform", "darwin"), \
                mock.patch.object(check.shutil, "which", side_effect={"nm": "/usr/bin/nm"}.get), \
                mock.patch.object(check.subprocess, "run", return_value=missing):
            self.assertEqual(check.find_nm(), "/usr/bin/nm")

    def test_a_program_that_does_not_link_or_hangs_fails(self):
        for error in (check.subprocess.CalledProcessError(1, "clang++"),
                      check.subprocess.TimeoutExpired("skottie_link", 1)):
            with self.subTest(error=error):
                self.run_effect = error
                failures, out, _ = self.run_check(self.COMPLETE, self.COMPLETE)
                self.assertEqual(failures, 1, out)


class WorkflowTests(unittest.TestCase):
    BUILD = (REPO_ROOT / ".github" / "workflows" / "build-skia.yml").read_text()
    CPU = (REPO_ROOT / ".github" / "workflows" / "build-skia-linux-cpu.yml").read_text()

    def test_both_workflows_check_the_link_before_packaging(self):
        for text in (self.BUILD, self.CPU):
            self.assertLess(text.index("tools/check_skottie_link.py"), text.index("zip -r"))

    def test_no_skjson_symbol_is_allowed_to_be_undefined(self):
        for text in (self.BUILD, self.CPU):
            self.assertNotIn("skjson", text)

    def test_the_check_knows_every_platform_of_the_matrix(self):
        matrix = json.loads((REPO_ROOT / ".github" / "build-skia-matrix.json").read_text())
        self.assertLessEqual({entry["platform"] for entry in matrix}, set(check.PLATFORMS))


if __name__ == "__main__":
    unittest.main()

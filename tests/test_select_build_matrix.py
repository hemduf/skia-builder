import importlib.util
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "select_build_matrix", REPO_ROOT / "tools" / "select_build_matrix.py"
)
matrix = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(matrix)

MATRIX_FILE = REPO_ROOT / ".github" / "build-skia-matrix.json"
ENTRIES = json.loads(MATRIX_FILE.read_text())


def platforms(entries):
    return [entry["platform"] for entry in entries]


class SelectTests(unittest.TestCase):
    def test_all_and_empty_select_every_entry(self):
        for value in ("all", "ALL", "", " all ", None):
            self.assertEqual(matrix.select(ENTRIES, value), ENTRIES, value)

    def test_one_platform_selects_only_its_entries(self):
        selected = matrix.select(ENTRIES, "wasm")
        self.assertEqual(platforms(selected), ["wasm"] * 2)
        self.assertEqual([entry["variant"] for entry in selected], ["gpu", "graphite"])
        self.assertEqual({entry["os"] for entry in selected}, {"ubuntu-latest"})

    def test_only_the_wasm_graphite_entry_is_experimental(self):
        experimental = [entry for entry in ENTRIES if entry.get("experimental")]
        self.assertEqual([(e["platform"], e["variant"]) for e in experimental],
                         [("wasm", "graphite")])

    def test_several_platforms_keep_matrix_order(self):
        selected = matrix.select(ENTRIES, " linux , MAC")
        self.assertEqual(platforms(selected), ["mac"] * 3 + ["linux"] * 2)

    def test_names_match_exactly_not_as_substrings(self):
        # The former step-level check matched "mac" inside any longer string.
        with self.assertRaisesRegex(matrix.SelectionError, "unknown platform"):
            matrix.select(ENTRIES, "macos")

    def test_unknown_platform_names_the_known_ones(self):
        with self.assertRaisesRegex(matrix.SelectionError,
                                    r"unknown platform\(s\): android; known: ios, linux"):
            matrix.select(ENTRIES, "wasm,android")

    def test_all_cannot_be_combined(self):
        with self.assertRaises(matrix.SelectionError):
            matrix.select(ENTRIES, "all,wasm")


class MatrixFileTests(unittest.TestCase):
    def test_every_entry_names_runner_platform_variant_and_arch(self):
        for entry in ENTRIES:
            for key in ("os", "platform", "variant", "arch"):
                self.assertIsInstance(entry.get(key), str, entry)

    def test_entries_are_unique(self):
        keys = [json.dumps(entry, sort_keys=True) for entry in ENTRIES]
        self.assertEqual(len(keys), len(set(keys)))


class MainTests(unittest.TestCase):
    def run_main(self, *args):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "output"
            output.write_text("")
            previous = os.environ.get("GITHUB_OUTPUT")
            os.environ["GITHUB_OUTPUT"] = str(output)
            try:
                with redirect_stdout(StringIO()) as stdout:
                    code = matrix.main(["--matrix", str(MATRIX_FILE), *args])
            finally:
                if previous is None:
                    del os.environ["GITHUB_OUTPUT"]
                else:
                    os.environ["GITHUB_OUTPUT"] = previous
            return code, stdout.getvalue(), output.read_text()

    def test_writes_the_selected_entries_as_one_output_line(self):
        code, stdout, output = self.run_main("--platforms", "wasm")
        self.assertEqual(code, 0)
        self.assertIn("build wasm wasm32 Release on ubuntu-latest", stdout)
        self.assertIn("build wasm wasm32 graphite Release on ubuntu-latest", stdout)
        name, _, value = output.strip().partition("=")
        self.assertEqual(name, "include")
        self.assertEqual(platforms(json.loads(value)), ["wasm"] * 2)

    def test_unknown_platform_fails_without_output(self):
        code, stdout, output = self.run_main("--platforms", "android")
        self.assertEqual(code, 1)
        self.assertIn("::error::", stdout)
        self.assertEqual(output, "")


if __name__ == "__main__":
    unittest.main()

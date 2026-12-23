import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_skia_dawn_direct", REPO_ROOT / "build-skia.py"
)
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)

# The exact lines of Skia chrome/m158 third_party/dawn/build_dawn.py around the
# two anchors, in a function so that the patched text can be executed.
DAWN_SNIPPET = (
    "def main(target_os):\n"
    "  # We want to build the other listed dawn components into one big library.\n"
    '  build_targets = ["webgpu_headers_gen", "dawn_proc", "dawn_native"]\n'
    "  configure_cmd = [\n"
    '      "-DDAWN_BUILD_MONOLITHIC_LIBRARY=OFF",\n'
    "  ]\n"
    "  return build_targets, configure_cmd\n"
)


def evaluate(content, target_os):
    namespace = {}
    exec(content, namespace)
    return namespace["main"](target_os)


class DirectEntryPointsPatchTests(unittest.TestCase):
    def test_macos_builds_the_monolithic_library(self):
        patched = build_skia.use_direct_dawn_entry_points(DAWN_SNIPPET)
        self.assertEqual(
            (["webgpu_headers_gen", "webgpu_dawn"], ["-DDAWN_BUILD_MONOLITHIC_LIBRARY=STATIC"]),
            evaluate(patched, "Darwin"),
        )

    def test_other_systems_are_unchanged(self):
        patched = build_skia.use_direct_dawn_entry_points(DAWN_SNIPPET)
        for target_os in ("Windows", "Linux", "iOS", "Android"):
            with self.subTest(target_os=target_os):
                self.assertEqual(evaluate(DAWN_SNIPPET, target_os), evaluate(patched, target_os))

    def test_patch_is_applied_once(self):
        patched = build_skia.use_direct_dawn_entry_points(DAWN_SNIPPET)
        self.assertEqual(patched, build_skia.use_direct_dawn_entry_points(patched))

    def test_rejects_upstream_drift(self):
        for anchor in (build_skia.DAWN_BUILD_TARGETS_ANCHOR, build_skia.DAWN_MONOLITHIC_ANCHOR):
            with self.subTest(anchor=anchor), self.assertRaisesRegex(RuntimeError, "exactly one"):
                build_skia.use_direct_dawn_entry_points(DAWN_SNIPPET.replace(anchor, ""))

    def test_only_macos_gpu_builds_patch_the_checkout(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "third_party" / "dawn" / "build_dawn.py"
            script.parent.mkdir(parents=True)
            cases = [("mac", "gpu", True), ("mac", "cpu", False), ("win", "gpu", False),
                     ("linux", "gpu", False), ("ios", "gpu", False)]
            for platform, variant, changed in cases:
                with self.subTest(platform=platform, variant=variant):
                    script.write_text(DAWN_SNIPPET)
                    builder = build_skia.SkiaBuildScript()
                    builder.platform = platform
                    builder.variant = variant
                    with mock.patch.object(build_skia, "SKIA_SRC_DIR", Path(directory)), \
                         contextlib.redirect_stdout(io.StringIO()):
                        builder.patch_dawn_direct_entry_points()
                    self.assertEqual(changed, script.read_text() != DAWN_SNIPPET)


class DirectEntryPointsCheckTests(unittest.TestCase):
    def test_accepts_direct_functions(self):
        build_skia.check_direct_dawn_entry_points(["_wgpuCreateInstance", "_wgpuDeviceTick"])

    def test_rejects_every_table_symbol(self):
        for symbol in build_skia.DAWN_TABLE_SYMBOLS:
            with self.subTest(symbol=symbol), self.assertRaisesRegex(RuntimeError, symbol):
                build_skia.check_direct_dawn_entry_points(["_wgpuCreateInstance", symbol])

    def test_rejects_missing_or_duplicate_functions(self):
        for symbols in ([], ["_wgpuCreateInstance"] * 2):
            with self.subTest(symbols=symbols), \
                 self.assertRaisesRegex(RuntimeError, "_wgpuCreateInstance"):
                build_skia.check_direct_dawn_entry_points(symbols)

    def test_verification_reads_the_requested_architecture(self):
        builder = build_skia.SkiaBuildScript()
        output = "_wgpuCreateInstance\n_dawnProcSetProcs\n"
        with mock.patch.object(
            build_skia.subprocess, "run",
            return_value=subprocess.CompletedProcess([], 0, stdout=output),
        ) as run, self.assertRaisesRegex(RuntimeError, "function table"):
            builder.verify_dawn_direct_entry_points("arm64", Path("libdawn_combined.a"))
        self.assertEqual(
            ["nm", "-gUj", "-arch", "arm64", "libdawn_combined.a"], run.call_args.args[0]
        )


if __name__ == "__main__":
    unittest.main()

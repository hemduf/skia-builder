import contextlib
import importlib.util
import io
import re
import subprocess
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "build_skia_unwind_tables", REPO_ROOT / "build-skia.py"
)
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)

UNWIND = build_skia.UNWIND_TABLES_CFLAG

# The exact lines of Skia chrome/m153 third_party/dawn/build_dawn.py around the
# anchor, so upstream drift is caught here rather than in a multi-hour build.
DAWN_SNIPPET = (
    "  else:\n"
    '    configure_cmd.append("-DTINT_BUILD_HLSL_WRITER=OFF")\n'
    '    cxx_flags.append("-w") # Silence warnings\n'
    "\n"
    "  if cxx_flags:\n"
)


class UnwindTablesGnArgsTests(unittest.TestCase):
    def generate(self, platform, arch, variant="gpu", target="device", crt="MT"):
        builder = build_skia.SkiaBuildScript()
        builder.platform = platform
        builder.variant = variant
        builder.config = "Release"
        builder.target = target
        builder.crt = crt
        captured = {}

        def run(command, *args, **kwargs):
            if command[0] == "xcrun":
                return subprocess.CompletedProcess(command, 0, stdout="/fixture/sdk\n")
            if command[0] == "./bin/gn":
                captured["args"] = command[-1].removeprefix("--args=")
                return subprocess.CompletedProcess(command, 0)
            raise AssertionError(f"unexpected command {command}")

        with mock.patch.object(build_skia.subprocess, "run", side_effect=run), \
             contextlib.redirect_stdout(io.StringIO()):
            builder.generate_gn_args(arch)
        return captured["args"]

    def extra_cflags(self, gn_args):
        # GN rejects a second assignment of an unused argument.
        assignments = re.findall(r"^\s*extra_cflags\s*=\s*\[(.*)\]\s*$", gn_args, re.MULTILINE)
        self.assertLessEqual(len(assignments), 1, gn_args)
        return re.findall(r'"([^"]*)"', assignments[0]) if assignments else []

    def test_apple_and_linux_gpu_builds_keep_unwind_tables(self):
        cases = [
            ("mac", "arm64", "device"),
            ("mac", "x86_64", "device"),
            ("ios", "arm64", "device"),
            ("ios", "arm64", "simulator"),
            ("visionos", "arm64", "device"),
            ("linux", "x64", "device"),
        ]
        for platform, arch, target in cases:
            with self.subTest(platform=platform, arch=arch, target=target):
                flags = self.extra_cflags(self.generate(platform, arch, target=target))
                self.assertIn(UNWIND, flags)

    def test_platform_flags_survive_in_the_single_assignment(self):
        ios = self.extra_cflags(self.generate("ios", "arm64", target="simulator"))
        self.assertEqual(["-target", "arm64-apple-ios14.0-simulator", "-isysroot", "/fixture/sdk"],
                         ios[:4])
        visionos = self.extra_cflags(self.generate("visionos", "arm64"))
        self.assertEqual(["-target", "arm64-apple-xros1.0", "-isysroot", "/fixture/sdk"],
                         visionos[:4])
        ios_cpu = self.extra_cflags(self.generate("ios", "arm64", variant="cpu"))
        self.assertIn("-miphoneos-version-min=14.0", ios_cpu)
        self.assertIn("-target", ios_cpu)
        self.assertIn(UNWIND, ios_cpu)

    def test_mac_deployment_target_shares_the_single_assignment(self):
        gn_args = self.generate("mac", "arm64")
        self.assertEqual(["-target", "arm64-apple-macos11.0", UNWIND], self.extra_cflags(gn_args))
        self.assertIn('extra_asmflags = [ "-target", "arm64-apple-macos11.0" ]', gn_args)

    def test_the_assembly_of_ios_has_the_target_of_its_other_objects(self):
        # icudtl_dat.S is the only assembly source. Without a target it is
        # marked as macOS, and no iOS program links with ICU.
        for arch, target, triple in (
                ("arm64", "device", "arm64-apple-ios14.0"),
                ("arm64", "simulator", "arm64-apple-ios14.0-simulator"),
                ("x86_64", "simulator", "x86_64-apple-ios14.0-simulator")):
            with self.subTest(triple=triple):
                gn_args = self.generate("ios", arch, target=target)
                blocks = re.findall(r"extra_asmflags = \[(.*?)\]", gn_args, re.DOTALL)
                self.assertEqual(1, len(blocks), gn_args)
                self.assertEqual(["-target", triple, "-isysroot", "/fixture/sdk"],
                                 re.findall(r'"([^"]*)"', blocks[0]))
                self.assertIn(triple, self.extra_cflags(gn_args))

    def test_min_version_overrides_reach_the_target_triples(self):
        original = build_skia.SkiaBuildScript.__init__

        def init(builder):
            original(builder)
            builder.mac_min_version = "12.0"
            builder.ios_min_version = "15.0"
            builder.visionos_min_version = "2.0"

        with mock.patch.object(build_skia.SkiaBuildScript, "__init__", init):
            self.assertIn("arm64-apple-macos12.0", self.extra_cflags(self.generate("mac", "arm64")))
            self.assertIn("arm64-apple-ios15.0-simulator",
                          self.extra_cflags(self.generate("ios", "arm64", target="simulator")))
            self.assertIn("arm64-apple-xros2.0", self.extra_cflags(self.generate("visionos", "arm64")))
            self.assertIn("-miphoneos-version-min=15.0",
                          self.extra_cflags(self.generate("ios", "arm64", variant="cpu")))

    def test_wasm_graphite_longjmp_flag_shares_the_single_assignment(self):
        gn_args = self.generate("wasm", "wasm32", variant="graphite")
        self.assertEqual(["-sSUPPORT_LONGJMP=wasm"], self.extra_cflags(gn_args))
        self.assertIn("skia_emdawnwebgpu_dir = ", gn_args)
        self.assertIn(f'skia_emsdk_dir = "{build_skia.EMSDK_DIR.as_posix()}"', gn_args)

    def test_every_gn_argument_is_assigned_once_per_build(self):
        # Repeats are allowed only where a later block overrides an earlier one
        # on purpose (the wasm graphite variant); release args must not repeat.
        names = re.findall(r"(?m)^\s*(\w+)\s*=", build_skia.RELEASE_GN_ARGS)
        self.assertEqual(len(names), len(set(names)), names)

    def test_mac_target_cpu_is_terminated_before_following_arguments(self):
        gn_args = self.generate("mac", "arm64")
        self.assertRegex(gn_args, r'(?m)^target_cpu = "arm64"$')

    def test_windows_and_wasm_are_unchanged(self):
        self.assertEqual(["/MD"], self.extra_cflags(self.generate("win", "x64", crt="MD")))
        self.assertEqual([], self.extra_cflags(self.generate("wasm", "wasm")))

    def test_package_summary_records_the_policy(self):
        builder = build_skia.SkiaBuildScript()
        builder.variant = "gpu"
        builder.config = "Release"
        builder.platform = "mac"
        self.assertIn("unwind_tables = true", builder.generate_gn_args_summary("arm64"))
        builder.platform = "win"
        self.assertNotIn("unwind_tables", builder.generate_gn_args_summary("x64"))


class DawnUnwindTablesPatchTests(unittest.TestCase):
    def test_adds_unwind_tables_after_the_warning_flag_once(self):
        patched = build_skia.add_dawn_unwind_tables(DAWN_SNIPPET)
        self.assertIn(
            '    cxx_flags.append("-w") # Silence warnings\n'
            f'    cxx_flags.append("{UNWIND}")',
            patched,
        )
        self.assertEqual(patched, build_skia.add_dawn_unwind_tables(patched))

    def test_rejects_upstream_drift(self):
        with self.assertRaisesRegex(RuntimeError, "Dawn cxx_flags anchor"):
            build_skia.add_dawn_unwind_tables("cxx_flags = []\n")

    def test_visionos_flag_override_keeps_unwind_tables(self):
        # get_visionos_settings() replaces CMAKE_C_FLAGS/CMAKE_CXX_FLAGS after
        # build_dawn.py set them, so it must repeat the unwind-table flag.
        source = (REPO_ROOT / "patches" / "apply_dawn_ios_visionos.py").read_text()
        overrides = re.findall(r'-DCMAKE_(?:C|CXX)_FLAGS=([^"]*)"', source)
        self.assertTrue(overrides)
        for flags in overrides:
            with self.subTest(flags=flags):
                self.assertIn(UNWIND, flags.split())


if __name__ == "__main__":
    unittest.main()

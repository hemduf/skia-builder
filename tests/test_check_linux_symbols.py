import importlib.util
import json
import os
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_linux_symbols", REPO_ROOT / "tools" / "check_linux_symbols.py"
)
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)

LIMITS = check.DEFAULT_MAX_VERSIONS
SKJSON = ("_ZN6skjson*", "_ZNK6skjson*")
M_REPLACE_COLD = "_ZNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEE15_M_replace_coldEPcmPKcmm"
IOS_BASE_LIBRARY_INIT = "_ZSt21ios_base_library_initv"

# GNU nm -P output of libraries of the Ubuntu 22.04 system (excerpts).
GLIBC_2_35 = textwrap.dedent("""\
    GLIBC_2.2.5 A 0
    memcpy@GLIBC_2.2.5 T c47b0 39
    memcpy@@GLIBC_2.14 i a9b30 c5
    strtol@@GLIBC_2.2.5 W 474a0 16
    strtoul@@GLIBC_2.2.5 W 47560 16
    strtoull@@GLIBC_2.2.5 W 47560 16
    sscanf@@GLIBC_2.2.5 T 62b90 c1
    pthread_once@@GLIBC_2.34 T 919a0 9
    pthread_once@GLIBC_2.2.5 T 919a0 9
""")
LIBC_NONSHARED = textwrap.dedent("""\
    /usr/lib/x86_64-linux-gnu/libc_nonshared.a[atexit.oS]:
    atexit T 0 15
""")
LIBSTDCXX_12 = textwrap.dedent("""\
    _Znwm@@GLIBCXX_3.4 T a9f10 5
    _ZdlPvm@@CXXABI_1.3.9 T a8c90 5
    _ZNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEE10_M_replaceEmmPKcm@@GLIBCXX_3.4.21 T 14c070 1f0
""")
FONTCONFIG = "FcInit T 1d7f0 2b\n"

# The same functions in the libraries of Ubuntu 24.04 (glibc 2.39, GCC 14).
GLIBC_2_39 = GLIBC_2_35 + textwrap.dedent("""\
    __isoc23_strtol@@GLIBC_2.38 T 4b1c0 16
    __isoc23_strtoul@@GLIBC_2.38 T 4b280 16
    __isoc23_strtoll@@GLIBC_2.38 T 4b1c0 16
    __isoc23_strtoull@@GLIBC_2.38 T 4b280 16
    __isoc23_sscanf@@GLIBC_2.38 T 64cd0 c1
""")
LIBSTDCXX_14 = LIBSTDCXX_12 + textwrap.dedent(f"""\
    {M_REPLACE_COLD}@@GLIBCXX_3.4.32 T 16e640 1e5
    {IOS_BASE_LIBRARY_INIT}@@GLIBCXX_3.4.32 T d4a10 5
""")


def nm_library(defined=(), undefined=(), weak_undefined=(), member="lib.o"):
    """GNU nm -P output of a static library with one member."""
    lines = [f"lib.a[{member}]:"]
    lines += [f"{name} T 0 10" for name in defined]
    lines += [f"{name} U" for name in undefined]
    lines += [f"{name} w" for name in weak_undefined]
    return "\n".join(lines) + "\n"


def library(defined=(), undefined=(), weak_undefined=()):
    return check.parse_nm(nm_library(defined, undefined, weak_undefined))


# The libraries of skia-build-linux-x64-gpu-release.zip as published for
# chrome/m158 (SHA-256 2a196899...c97), built on ubuntu-latest: each one's
# undefined symbols that the package itself does not define, as the check
# reports them against Ubuntu 22.04.
PUBLISHED_M158 = {
    "libskia.a": library(
        defined=["_ZN8SkStringC1Ev", "_ZN6SkPathC1Ev"],
        undefined=["__isoc23_strtol", "__isoc23_strtoull", "__isoc23_sscanf",
                   M_REPLACE_COLD, "memcpy", "atexit", "_Znwm", "FcInit"],
    ),
    "libskshaper.a": library(undefined=["__isoc23_strtol", "__isoc23_strtoul"]),
    "libskunicode_icu.a": library(undefined=["__isoc23_strtol", "__isoc23_strtoul"]),
    "libsvg.a": library(undefined=["__isoc23_strtol", "_ZN8SkStringC1Ev"]),
    "libskottie.a": library(
        undefined=["__isoc23_strtol", "_ZN6skjson3DOMC1EPKcm", "_ZNK6skjson5Value8toStringEv"]
    ),
    "libsksg.a": library(undefined=["__isoc23_strtol", "_ZN6SkPathC1Ev"]),
    "libdawn_combined.a": library(
        undefined=["__isoc23_strtol", "__isoc23_strtoul", "__isoc23_strtoll",
                   "__isoc23_strtoull", M_REPLACE_COLD, IOS_BASE_LIBRARY_INIT,
                   "pthread_once"],
    ),
}

# What the same libraries need once built against glibc 2.35 and GCC 12.
REBUILT_M158 = {
    "libskia.a": library(
        defined=["_ZN8SkStringC1Ev", "_ZN6SkPathC1Ev"],
        undefined=["strtol", "strtoull", "sscanf", "memcpy", "atexit", "_Znwm",
                   "_ZNSt7__cxx1112basic_stringIcSt11char_traitsIcESaIcEE10_M_replaceEmmPKcm",
                   "FcInit", "_GLOBAL_OFFSET_TABLE_"],
        weak_undefined=["__cxa_thread_atexit_impl"],
    ),
    "libskottie.a": library(undefined=["strtol", "_ZN6skjson3DOMC1EPKcm"]),
    "libdawn_combined.a": library(
        undefined=["strtol", "strtoul", "strtoull", "pthread_once", "_ZdlPvm",
                   "__start_dawn_section", "__stop_dawn_section"],
    ),
}


def references(*outputs):
    return check.reference_symbols(outputs)


UBUNTU_22_04 = references(GLIBC_2_35, LIBC_NONSHARED, LIBSTDCXX_12, FONTCONFIG)
UBUNTU_24_04 = references(GLIBC_2_39, LIBC_NONSHARED, LIBSTDCXX_14, FONTCONFIG)


class ParseTests(unittest.TestCase):
    def test_gnu_archive_output(self):
        defined, undefined = check.parse_nm(textwrap.dedent("""\
            /pkg/libsvg.a[libsvg.SkSVGAttribute.o]:
            _ZN27SkSVGPresentationAttributes11MakeInitialEv T 0 7ec
            _ZN8SkStringC1EOS_ U
            _ZNSt6vectorI11SkSVGLengthSaIS0_EEaSERKS2_ W 0 10b
            __cxa_thread_atexit_impl w
            memcpy U
        """))
        self.assertEqual(defined, {
            "_ZN27SkSVGPresentationAttributes11MakeInitialEv",
            "_ZNSt6vectorI11SkSVGLengthSaIS0_EEaSERKS2_",
        })
        self.assertEqual(undefined, {"_ZN8SkStringC1EOS_", "memcpy"})

    def test_llvm_archive_output(self):
        defined, undefined = check.parse_nm(textwrap.dedent("""\

            libsvg.SkSVGAttribute.o:
            _ZN27SkSVGPresentationAttributes11MakeInitialEv T 0 7ec
            _ZN8SkStringC1EOS_ U 0 0
            memcpy U 0 0
        """))
        self.assertEqual(defined, {"_ZN27SkSVGPresentationAttributes11MakeInitialEv"})
        self.assertEqual(undefined, {"_ZN8SkStringC1EOS_", "memcpy"})

    def test_versions_of_shared_library_symbols(self):
        symbols = references(GLIBC_2_35)
        self.assertEqual(symbols["memcpy"], {"GLIBC_2.2.5", "GLIBC_2.14"})
        self.assertEqual(symbols["strtol"], {"GLIBC_2.2.5"})
        self.assertEqual(references(LIBC_NONSHARED)["atexit"], {None})

    def test_split_version(self):
        self.assertEqual(check.split_version("memcpy@@GLIBC_2.14"), ("memcpy", "GLIBC_2.14"))
        self.assertEqual(check.split_version("memcpy@GLIBC_2.2.5"), ("memcpy", "GLIBC_2.2.5"))
        self.assertEqual(check.split_version("atexit"), ("atexit", None))

    def test_version_limits(self):
        self.assertTrue(check.version_is_too_new("GLIBC_2.38", LIMITS))
        self.assertTrue(check.version_is_too_new("GLIBC_2.36", LIMITS))
        self.assertFalse(check.version_is_too_new("GLIBC_2.35", LIMITS))
        self.assertFalse(check.version_is_too_new("GLIBC_2.2.5", LIMITS))
        self.assertTrue(check.version_is_too_new("GLIBCXX_3.4.31", LIMITS))
        self.assertFalse(check.version_is_too_new("GLIBCXX_3.4.30", LIMITS))
        self.assertTrue(check.version_is_too_new("CXXABI_1.3.14", LIMITS))
        self.assertFalse(check.version_is_too_new("CXXABI_1.3.13", LIMITS))
        # Namespaces without a limit, and no version at all, are accepted.
        self.assertFalse(check.version_is_too_new("GCC_14.0.0", LIMITS))
        self.assertFalse(check.version_is_too_new(None, LIMITS))


class PublishedArchiveTests(unittest.TestCase):
    """The check fails on the published archive and passes on a rebuilt one."""

    EXPECTED = {
        "libdawn_combined.a": [
            M_REPLACE_COLD, IOS_BASE_LIBRARY_INIT, "__isoc23_strtol",
            "__isoc23_strtoll", "__isoc23_strtoul", "__isoc23_strtoull",
        ],
        "libskia.a": [M_REPLACE_COLD, "__isoc23_sscanf", "__isoc23_strtol", "__isoc23_strtoull"],
        "libskottie.a": ["__isoc23_strtol"],
        "libsksg.a": ["__isoc23_strtol"],
        "libskshaper.a": ["__isoc23_strtol", "__isoc23_strtoul"],
        "libskunicode_icu.a": ["__isoc23_strtol", "__isoc23_strtoul"],
        "libsvg.a": ["__isoc23_strtol"],
    }

    def symbols(self, problems):
        return {lib: [symbol for symbol, _ in found] for lib, found in problems.items()}

    def test_published_archive_fails_against_ubuntu_22_04(self):
        problems = check.find_problems(PUBLISHED_M158, UBUNTU_22_04, LIMITS, SKJSON)
        self.assertEqual(self.symbols(problems), self.EXPECTED)
        self.assertIn(("__isoc23_strtol", "not defined by the reference libraries"),
                      problems["libsvg.a"])

    def test_published_archive_fails_against_newer_libraries_by_version(self):
        problems = check.find_problems(PUBLISHED_M158, UBUNTU_24_04, LIMITS, SKJSON)
        self.assertEqual(self.symbols(problems), self.EXPECTED)
        reasons = dict(problems["libdawn_combined.a"])
        self.assertEqual(reasons["__isoc23_strtoll"], "needs GLIBC_2.38")
        self.assertEqual(reasons[M_REPLACE_COLD], "needs GLIBCXX_3.4.32")
        self.assertEqual(reasons[IOS_BASE_LIBRARY_INIT], "needs GLIBCXX_3.4.32")

    def test_rebuilt_archive_passes(self):
        for system in (UBUNTU_22_04, UBUNTU_24_04):
            self.assertEqual(check.find_problems(REBUILT_M158, system, LIMITS, SKJSON), {})

    def test_the_reader_of_the_package_needs_no_exception(self):
        package = dict(REBUILT_M158)
        package["libjsonreader.a"] = library(defined=["_ZN6skjson3DOMC1EPKcm"], undefined=["memcpy"])
        self.assertEqual(check.find_problems(package, UBUNTU_22_04, LIMITS), {})

    def test_skjson_is_reported_unless_allowed(self):
        problems = check.find_problems(REBUILT_M158, UBUNTU_22_04, LIMITS)
        self.assertEqual(self.symbols(problems), {"libskottie.a": ["_ZN6skjson3DOMC1EPKcm"]})

    def test_raising_the_limits_accepts_newer_versions(self):
        limits = {"GLIBC": "2.39", "GLIBCXX": "3.4.33", "CXXABI": "1.3.15"}
        self.assertEqual(check.find_problems(PUBLISHED_M158, UBUNTU_24_04, limits, SKJSON), {})


class FindProblemsTests(unittest.TestCase):
    def test_symbol_defined_by_another_library_of_the_package(self):
        libraries = {
            "libsvg.a": library(undefined=["_ZN8SkStringC1Ev"]),
            "libskia.a": library(defined=["_ZN8SkStringC1Ev"]),
        }
        self.assertEqual(check.find_problems(libraries, {}, LIMITS), {})

    def test_an_old_compatibility_version_is_enough(self):
        system = references("memcpy@@GLIBC_2.40 T 0 1\nmemcpy@GLIBC_2.2.5 T 0 1\n")
        libraries = {"libskia.a": library(undefined=["memcpy"])}
        self.assertEqual(check.find_problems(libraries, system, LIMITS), {})

    def test_only_newer_versions_fail_with_the_oldest_one(self):
        system = references("f@@GLIBC_2.40 T 0 1\nf@GLIBC_2.38 T 0 1\n")
        libraries = {"libskia.a": library(undefined=["f"])}
        self.assertEqual(check.find_problems(libraries, system, LIMITS),
                         {"libskia.a": [("f", "needs GLIBC_2.38")]})

    def test_weak_and_linker_symbols_are_not_required(self):
        libraries = {"libskia.a": library(
            undefined=["_GLOBAL_OFFSET_TABLE_", "__dso_handle", "__start_foo", "__stop_foo"],
            weak_undefined=["__cxa_thread_atexit_impl", "_ITM_registerTMCloneTable"],
        )}
        self.assertEqual(check.find_problems(libraries, {}, LIMITS), {})


@unittest.skipIf(os.name == "nt", "uses a fake nm script")
class CommandLineTests(unittest.TestCase):
    """main() with a fake nm that prints canned output for each file."""

    def run_check(self, libraries, system_outputs, extra_args=()):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            outputs = {}
            libdir = tmp / "pkg"
            libdir.mkdir()
            for name, text in libraries.items():
                (libdir / name).write_text("")
                outputs[os.path.realpath(libdir / name)] = text
            root = tmp / "root"
            lib = root / "usr" / "lib" / "x86_64-linux-gnu"
            lib.mkdir(parents=True)
            for soname in check.DEFAULT_REFERENCE_LIBRARIES:
                (lib / soname).write_text("")
                outputs[os.path.realpath(lib / soname)] = system_outputs.get(soname, "")
            canned = tmp / "canned.json"
            canned.write_text(json.dumps(outputs))
            nm = tmp / "nm"
            nm.write_text(f"#!{sys.executable}\nimport json, sys\n"
                          f"print(json.load(open({str(canned)!r}))[sys.argv[-1]], end='')\n")
            nm.chmod(0o755)
            stdout = StringIO()
            with redirect_stdout(stdout):
                code = check.main([str(libdir), "--root", str(root), "--nm", str(nm), *extra_args])
            return code, stdout.getvalue()

    SYSTEM = {
        "libc.so.6": GLIBC_2_35,
        "libc_nonshared.a": LIBC_NONSHARED,
        "libstdc++.so.6": LIBSTDCXX_12,
        "libfontconfig.so.1": FONTCONFIG,
    }

    def test_fails_on_the_published_archive(self):
        libraries = {
            "libskia.a": nm_library(undefined=["__isoc23_strtol", "memcpy", "atexit"]),
            "libsvg.a": nm_library(undefined=["strtol"]),
        }
        code, out = self.run_check(libraries, self.SYSTEM)
        self.assertEqual(code, 1, out)
        self.assertIn("libskia.a:", out)
        self.assertIn("__isoc23_strtol", out)
        self.assertNotIn("libsvg.a:", out)

    def test_passes_with_allowed_symbols(self):
        libraries = {"libskottie.a": nm_library(undefined=["strtol", "_ZN6skjson3DOMC1EPKcm"])}
        code, out = self.run_check(libraries, self.SYSTEM,
                                   ["--allow-undefined", "_ZN6skjson*"])
        self.assertEqual(code, 0, out)
        self.assertIn("OK: the 1 libraries", out)

    def test_custom_limit(self):
        system = dict(self.SYSTEM, **{"libc.so.6": GLIBC_2_39})
        libraries = {"libskia.a": nm_library(undefined=["__isoc23_strtol"])}
        self.assertEqual(self.run_check(libraries, system)[0], 1)
        code, out = self.run_check(libraries, system, ["--max-version", "GLIBC=2.38"])
        self.assertEqual(code, 0, out)

    def test_no_library_is_an_error(self):
        with redirect_stdout(StringIO()):
            self.assertEqual(self.run_check({}, self.SYSTEM)[0], 2)


class WorkflowTests(unittest.TestCase):
    MATRIX = json.loads((REPO_ROOT / ".github" / "build-skia-matrix.json").read_text())
    BUILD = (REPO_ROOT / ".github" / "workflows" / "build-skia.yml").read_text()
    CPU = (REPO_ROOT / ".github" / "workflows" / "build-skia-linux-cpu.yml").read_text()

    def linux_entry(self, arch):
        (entry,) = [e for e in self.MATRIX if e["platform"] == "linux" and e["arch"] == arch]
        return entry

    def test_linux_x64_builds_in_ubuntu_22_04(self):
        self.assertEqual(self.linux_entry("x64")["container"]["image"], "ubuntu:22.04")
        self.assertIn("container: ${{ matrix.container }}", self.BUILD)
        self.assertIn("image: ubuntu:22.04", self.CPU)
        self.assertIn("container: ${{ matrix.container }}", self.CPU)

    def test_linux_arm64_is_unchanged(self):
        entry = self.linux_entry("arm64")
        self.assertEqual(entry["os"], "ubuntu-24.04-arm")
        self.assertNotIn("container", entry)

    def test_only_linux_x64_uses_a_container(self):
        with_container = [(e["platform"], e["arch"]) for e in self.MATRIX if "container" in e]
        self.assertEqual(with_container, [("linux", "x64")])

    def test_both_workflows_check_the_x64_symbols_before_packaging(self):
        for text in (self.BUILD, self.CPU):
            check_at = text.index("python3 tools/check_linux_symbols.py")
            package_at = text.index("zip -r")
            self.assertLess(check_at, package_at)
            self.assertIn("libstdc++-12-dev", text)
            self.assertIn("Selected GCC installation: /usr/lib/gcc/x86_64-linux-gnu/12$", text)


if __name__ == "__main__":
    unittest.main()

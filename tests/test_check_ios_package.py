import importlib.util
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "check_ios_package", REPO_ROOT / "tools" / "check_ios_package.py")
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)
build_skia = check.build_script()


def load_commands(name, platform, minimum="14.0"):
    """What `otool -l` prints for one object of a library."""
    return (f"/tmp/with (1) brackets/libskia.a({name}):\n"
            "Load command 0\n      cmd LC_SEGMENT_64\n  cmdsize 312\n  segname \n"
            "Load command 1\n      cmd LC_BUILD_VERSION\n  cmdsize 24\n"
            f" platform {platform}\n    minos {minimum}\n      sdk 18.5\n   ntools 0\n"
            "Load command 2\n      cmd LC_SYMTAB\n  cmdsize 24\n")


def icu_data(**changes):
    """An ICU data package with the word data; None removes a part."""
    header = (b"\x20\0\xda\x27\x14\0\0\0\0\0\x02\0CmnD" + bytes(16))
    items = {"brkitr/cjdict.dict": b"dictionary", "brkitr/ja.res": b"ja", "brkitr/word.brk": b"rules",
             "zone/zh.res": b"zones"}
    for name, content in changes.items():
        items[{"cjdict": "brkitr/cjdict.dict", "ja": "brkitr/ja.res", "word": "brkitr/word.brk"}[name]] = content
    return build_skia.write_icu_data(header, "icudt78l", {name: content.ljust(16) for name, content
                                                          in items.items() if content is not None})


NO_VERSION = "libskia.a(plain.o):\nLoad command 0\n      cmd LC_SYMTAB\n  cmdsize 24\n"


class VersionTests(unittest.TestCase):
    def problems(self, text, platform=2, minimum="14.0"):
        return check.version_problems(check.object_versions(text), platform, minimum)

    def test_objects_of_the_target_are_accepted(self):
        self.assertEqual([], self.problems(load_commands("a.o", 2) + load_commands("b.o", 2)))

    def test_an_object_marked_as_macos_is_named(self):
        # The ICU data of the packages before December 2026.
        problems = self.problems(load_commands("a.o", 2) +
                                 load_commands("libicu.icudtl_dat.o", 1, "11.0"))
        self.assertEqual(["libicu.icudtl_dat.o is for platform 1, minimum 11.0; "
                          "expected platform 2, minimum 14.0"], problems)

    def test_the_simulator_and_the_device_are_two_platforms(self):
        self.assertEqual(1, len(self.problems(load_commands("a.o", 2), platform=7)))
        self.assertEqual(1, len(self.problems(load_commands("a.o", 7), platform=2)))

    def test_another_minimum_system_is_refused(self):
        self.assertEqual(1, len(self.problems(load_commands("a.o", 2, "18.0"))))

    def test_a_minimum_without_its_zero_is_the_same(self):
        # The compiler writes the target ios15 as 15.0.
        self.assertEqual([], self.problems(load_commands("a.o", 2, "15.0"), minimum="15"))
        self.assertEqual(1, len(self.problems(load_commands("a.o", 2, "15.1"), minimum="15")))
        self.assertEqual(1, len(self.problems(load_commands("a.o", 2, "1.0"), minimum="10")))

    def test_two_objects_of_one_name_are_both_read(self):
        self.assertEqual(1, len(self.problems(load_commands("a.o", 1) + load_commands("a.o", 2))))

    def test_an_object_without_a_platform_is_refused(self):
        self.assertEqual(["plain.o has no platform"],
                         self.problems(load_commands("a.o", 2) + NO_VERSION))

    def test_an_empty_library_is_refused(self):
        self.assertEqual(["no object"], self.problems("libskia.a:\n"))


class WordDataTests(unittest.TestCase):
    def problems(self, *packages, slices=None):
        library = b"!<arch>" + b"code".join(packages) + b"code"
        return check.word_data_problems(library, icu_data(), slices or len(packages), build_skia)

    def test_the_data_of_the_other_platforms_is_accepted(self):
        self.assertEqual([], self.problems(icu_data()))
        self.assertEqual([], self.problems(icu_data(), icu_data()))

    def test_a_package_without_the_dictionary_is_refused(self):
        self.assertEqual(["the ICU data has no brkitr/cjdict.dict"], self.problems(icu_data(cjdict=None)))

    def test_rules_that_do_not_use_the_dictionary_are_refused(self):
        for part, name in (("word", "word.brk"), ("ja", "ja.res")):
            with self.subTest(part):
                self.assertEqual([f"brkitr/{name} of the ICU data is not that of the other platforms"],
                                 self.problems(icu_data(**{part: b"old"})))

    def test_every_architecture_is_read(self):
        self.assertEqual(1, len(self.problems(icu_data(), icu_data(cjdict=None))))
        self.assertEqual(["1 ICU data packages for 2 architectures"], self.problems(icu_data(), slices=2))
        self.assertEqual(["0 ICU data packages for 1 architectures"], self.problems(b"", slices=1))

    def test_a_reference_without_the_dictionary_is_refused(self):
        self.assertEqual(["the reference ICU data has no brkitr/cjdict.dict"],
                         check.word_data_problems(icu_data(), icu_data(cjdict=None), 1, build_skia))


class LinkCommandTests(unittest.TestCase):
    def test_every_library_of_skia_is_linked(self):
        self.assertEqual({f"lib{name}.a" for name in check.LINK_ORDER},
                         set(build_skia.LIBS["ios"]))

    def test_libraries_that_the_program_does_not_call_are_linked_whole(self):
        command = check.link_command("device", Path("lib"), "arm64", Path("include"),
                                     "14.0", Path("program"))
        for name in ("skparagraph", "svg", "skshaper"):
            self.assertIn(f"-Wl,-force_load,{Path('lib', f'lib{name}.a')}", command)

    def test_the_target_selects_the_sdk_and_the_triple(self):
        for target, sdk, triple in (("device", "iphoneos", "arm64-apple-ios14.0"),
                                    ("simulator", "iphonesimulator", "arm64-apple-ios14.0-simulator")):
            with self.subTest(target=target):
                command = check.link_command(target, Path("lib"), "arm64", Path("include"),
                                             "14.0", Path("program"))
                self.assertEqual(["xcrun", "--sdk", sdk], command[:3])
                self.assertEqual(triple, command[command.index("-target") + 1])


class CheckTests(unittest.TestCase):
    """check() on a package of empty files, with the tools of Xcode replaced."""

    def check(self, target="simulator", missing=None, archs="arm64 x86_64", platform=7, link=0,
              data=None):
        commands = []

        def output(command):
            commands.append(command[0])
            if command[0] == "lipo":
                return archs
            if command[0] == "otool":
                return load_commands("a.o", platform)
            if link == "hang":
                raise subprocess.TimeoutExpired(command, check.TIMEOUT)
            if link:
                raise subprocess.CalledProcessError(link, command, stderr="ld: refused")
            return ""

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for arch in check.TARGETS[target][3]:
                directory = root / "Release" / f"{target}-{arch}"
                directory.mkdir(parents=True)
                for name in build_skia.LIBS["ios"]:
                    if (arch, name) != missing:
                        (directory / name).write_bytes(
                            (data or icu_data()) * len(archs.split()) if "icu" in name else b"")
            log = StringIO()
            with mock.patch.object(check, "output", side_effect=output), redirect_stdout(log):
                failures = check.check(target, root, Path("include"), "14.0", build_skia.LIBS["ios"],
                                       icu_data(), build_skia)
        return failures, log.getvalue(), commands.count("xcrun")

    def test_a_complete_package_links_once_for_each_architecture(self):
        self.assertEqual((0, 2), self.check()[::2])
        self.assertEqual((0, 1), self.check("device", archs="arm64 arm64e", platform=2)[::2])

    def test_a_missing_library_fails_and_the_other_architecture_is_still_checked(self):
        failures, log, links = self.check(missing=("x86_64", "libskunicode_icu.a"))
        self.assertEqual((1, 1), (failures, links))
        self.assertRegex(log, r"FAIL .*simulator-x86_64.libskunicode_icu\.a: not in the package")

    def test_a_package_that_finds_no_chinese_words_fails_without_a_link(self):
        failures, log, links = self.check(data=icu_data(cjdict=None))
        self.assertEqual((2, 0), (failures, links))
        self.assertRegex(log, r"FAIL .*libskunicode_icu\.a: the ICU data has no brkitr/cjdict\.dict")

    def test_a_missing_architecture_fails(self):
        failures, log, _ = self.check(archs="arm64")
        self.assertEqual(len(build_skia.LIBS["ios"]), failures)
        self.assertIn("has arm64, not x86_64", log)

    def test_a_package_for_the_other_target_fails_without_a_link(self):
        failures, _, links = self.check(platform=2)
        self.assertGreater(failures, 0)
        self.assertEqual(0, links)

    def test_a_program_that_does_not_link_fails(self):
        failures, log, _ = self.check(link=1)
        self.assertEqual(2, failures)
        self.assertIn("ld: refused", log)

    def test_a_tool_that_hangs_fails_and_the_other_architecture_is_still_checked(self):
        self.assertEqual((2, 2), self.check(link="hang")[::2])


if __name__ == "__main__":
    unittest.main()

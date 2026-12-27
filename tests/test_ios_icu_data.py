import contextlib
import importlib.util
import io
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("build_skia_icu_data", REPO_ROOT / "build-skia.py")
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)

HEADER = (struct.pack("<HBB", 32, 0xDA, 0x27) + struct.pack("<HHBBBB", 20, 0, 0, 0, 2, 0) +
          b"CmnD" + bytes(16))
IOS = {"brkitr/ja.res": b"ja of iOS".ljust(16), "brkitr/word.brk": b"rules of iOS".ljust(16),
       "zone/zh.res": b"zones".ljust(32)}
COMMON = {"af.res": b"names".ljust(16), "brkitr/cjdict.dict": b"dictionary".ljust(48),
          "brkitr/ja.res": b"ja".ljust(16), "brkitr/word.brk": b"rules".ljust(32)}


def package(items, prefix="icudt78l"):
    return build_skia.write_icu_data(HEADER, prefix, items)


class IcuDataTests(unittest.TestCase):
    def test_a_package_is_read_and_written_back(self):
        data = package(IOS)
        self.assertEqual((HEADER, "icudt78l", IOS), build_skia.read_icu_data(data))
        self.assertEqual(data, build_skia.write_icu_data(*build_skia.read_icu_data(data)))
        self.assertEqual(IOS, build_skia.read_icu_data(b"object" + data, 6)[2])

    def test_contents_are_aligned_as_in_the_files_of_icu(self):
        data = package(COMMON)
        for index in range(len(COMMON)):
            self.assertEqual(0, struct.unpack_from("<II", data, 32 + 4 + 8 * index)[1] % 16)

    def test_only_the_word_data_changes(self):
        merged = build_skia.read_icu_data(build_skia.add_cj_word_data(package(IOS), package(COMMON)))[2]
        self.assertEqual({**{name: COMMON[name] for name in build_skia.CJ_WORD_DATA},
                          "zone/zh.res": IOS["zone/zh.res"]}, merged)

    def test_common_data_without_a_part_is_refused(self):
        for name in build_skia.CJ_WORD_DATA:
            common = {key: value for key, value in COMMON.items() if key != name}
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, f"has no {name}"):
                build_skia.add_cj_word_data(package(IOS), package(common))

    def test_data_of_another_icu_is_refused(self):
        with self.assertRaisesRegex(ValueError, "icudt78l, the common data icudt79l"):
            build_skia.add_cj_word_data(package(IOS), package(COMMON, "icudt79l"))

    def test_a_damaged_package_is_refused(self):
        data = package(IOS)
        huge_count = data[:32] + struct.pack("<I", 0xFFFFFFFF) + data[36:]
        far_content = data[:40] + struct.pack("<I", 0xFFFFFFF0) + data[44:]
        for name, damaged in (("empty", b""), ("header only", data[:32]), ("cut table", data[:44]),
                              ("other type", data.replace(b"CmnD", b"Brk ")),
                              ("count", huge_count), ("offset", far_content)):
            with self.subTest(name), self.assertRaises(ValueError):
                build_skia.read_icu_data(damaged)


class PatchTests(unittest.TestCase):
    def patch(self, platform, xcframework=False):
        """The ICU data for iOS after the patch step of this platform."""
        with tempfile.TemporaryDirectory() as temporary:
            icu = Path(temporary, "third_party", "externals", "icu")
            for directory, items in (("ios", IOS), ("common", COMMON)):
                (icu / directory).mkdir(parents=True)
                (icu / directory / "icudtl.dat").write_bytes(package(items))
            builder = build_skia.SkiaBuildScript()
            builder.platform, builder.xcframework = platform, xcframework
            with mock.patch.object(build_skia, "SKIA_SRC_DIR", Path(temporary)), \
                 contextlib.redirect_stdout(io.StringIO()):
                builder.patch_ios_icu_data()
            self.assertEqual(package(COMMON), (icu / "common" / "icudtl.dat").read_bytes())
            return (icu / "ios" / "icudtl.dat").read_bytes()

    def test_ios_gets_the_words(self):
        merged = build_skia.add_cj_word_data(package(IOS), package(COMMON))
        self.assertEqual(merged, self.patch("ios"))
        self.assertEqual(merged, self.patch("mac", xcframework=True))

    def test_other_platforms_keep_the_data(self):
        for platform in ("mac", "visionos", "win", "linux", "wasm"):
            with self.subTest(platform):
                self.assertEqual(package(IOS), self.patch(platform))

    def test_sync_restores_the_data_for_a_later_visionos_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            icu = Path(temporary, "third_party", "externals", "icu")
            (icu / "ios").mkdir(parents=True)
            data = icu / "ios" / "icudtl.dat"
            data.write_bytes(package(IOS))

            def git(*args):
                subprocess.run(["git", "-C", str(icu), "-c", "user.name=t", "-c", "user.email=t@t",
                                "-c", "core.autocrlf=false", *args], check=True, capture_output=True)

            git("init")
            git("config", "core.autocrlf", "false")
            git("add", ".")
            git("commit", "-m", "data")
            data.write_bytes(b"patched")
            run = subprocess.run

            def without_sync(command, **options):
                if command[-1] != "tools/git-sync-deps":
                    run(command, **options)

            with mock.patch.object(build_skia, "SKIA_SRC_DIR", Path(temporary)), \
                 mock.patch.object(build_skia.os, "chdir"), \
                 mock.patch.object(build_skia.subprocess, "run", side_effect=without_sync), \
                 contextlib.redirect_stdout(io.StringIO()):
                build_skia.SkiaBuildScript().sync_deps()
            self.assertEqual(package(IOS), data.read_bytes())


if __name__ == "__main__":
    unittest.main()

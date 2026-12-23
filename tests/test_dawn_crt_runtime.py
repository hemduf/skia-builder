import contextlib
import importlib.util
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('build_skia_dawn_crt', ROOT / 'build-skia.py')
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)

# The lines of Skia chrome/m158 third_party/dawn/cmake_utils.py that are patched.
CMAKE_UTILS = '''  win_cfgs.append("-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded")
  win_cfgs.append("-DABSL_MSVC_STATIC_RUNTIME=ON")
'''

# The lines of the Abseil that Skia chrome/m158 pins.
ABSEIL_CMAKE = '''if(ABSL_MSVC_STATIC_RUNTIME)
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
else()
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>DLL")
endif()
'''


class DawnCrtRuntimeTests(unittest.TestCase):
    def test_dawn_uses_the_crt_of_the_skia_libraries(self):
        """The checkout is shared, so each configuration follows every other one."""
        runtimes = {('MT', 'Release'): 'MultiThreaded', ('MD', 'Release'): 'MultiThreadedDLL',
                    ('MT', 'Debug'): 'MultiThreadedDebug', ('MD', 'Debug'): 'MultiThreadedDebugDLL'}
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(build_skia, 'SKIA_SRC_DIR', Path(tmp)), \
             contextlib.redirect_stdout(io.StringIO()):
            source = Path(tmp) / 'third_party' / 'dawn' / 'cmake_utils.py'
            source.parent.mkdir(parents=True)
            source.write_text(CMAKE_UTILS)
            abseil = Path(tmp) / 'third_party' / 'externals' / 'abseil-cpp' / 'CMakeLists.txt'
            abseil.parent.mkdir(parents=True)
            abseil.write_text(ABSEIL_CMAKE)
            for before in runtimes:
                for after, runtime in runtimes.items():
                    for crt, config in (before, after):
                        builder = build_skia.SkiaBuildScript()
                        builder.platform, builder.crt, builder.config = 'win', crt, config
                        builder.patch_dawn_crt_runtime()
                    with self.subTest(before=before, after=after):
                        self.assertIn(f'RUNTIME_LIBRARY=MultiThreaded{runtime[13:]}"', source.read_text())
                        # Dawn's CMake build type is never Debug on Windows.
                        expected = (ABSEIL_CMAKE if after[1] == 'Release' else
                                    ABSEIL_CMAKE.replace('$<$<CONFIG:Debug>:Debug>', 'Debug'))
                        self.assertEqual(expected, abseil.read_text())

    def test_another_abseil_commit_can_be_checked_out_after_the_edit(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.chdir(tmp), \
             mock.patch.object(build_skia, 'SKIA_SRC_DIR', Path(tmp)), \
             contextlib.redirect_stdout(io.StringIO()):
            abseil = Path(tmp) / 'third_party' / 'externals' / 'abseil-cpp'
            abseil.mkdir(parents=True)

            def git(*args):
                return subprocess.run(['git', '-C', str(abseil), '-c', 'user.name=t', '-c', 'user.email=t@t', *args],
                                      check=True, capture_output=True, text=True).stdout.strip()

            git('init', '-q')
            cmake = abseil / 'CMakeLists.txt'
            commits = []
            for content in (ABSEIL_CMAKE, '# newer\n' + ABSEIL_CMAKE):
                cmake.write_text(content)
                git('add', '.')
                git('commit', '-qm', 'x')
                commits.append(git('rev-parse', 'HEAD'))
            cmake.write_text(content.replace('$<$<CONFIG:Debug>:Debug>', 'Debug'))

            # What tools/git-sync-deps does for a dependency whose pin moved.
            tools = Path(tmp) / 'tools'
            tools.mkdir()
            (tools / 'git-sync-deps').write_text(
                'import subprocess\n'
                f'subprocess.run(["git", "-C", {str(abseil)!r}, "checkout", "-q", {commits[0]!r}], check=True)\n')
            build_skia.SkiaBuildScript().sync_deps()
            self.assertEqual(ABSEIL_CMAKE, cmake.read_text())


if __name__ == '__main__':
    unittest.main()

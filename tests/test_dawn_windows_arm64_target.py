import contextlib
import importlib.util
import io
import platform
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('build_skia_dawn_arm64', ROOT / 'build-skia.py')
build_skia = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build_skia)

# The lines of Skia chrome/m158 third_party/dawn/cmake_utils.py that are patched.
CMAKE_UTILS = '''def configure(args, win_cfgs, win_cxx, join):
    win_cfgs.append("-DABSL_MSVC_STATIC_RUNTIME=ON")
    return join(args.target_cpu, "rc.exe"), join(args.target_cpu, "mt.exe")
'''


class DawnWindowsArm64TargetTests(unittest.TestCase):
    def test_dawn_targets_arm64_with_the_tools_of_the_host(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'third_party' / 'dawn' / 'cmake_utils.py'
            source.parent.mkdir(parents=True)
            source.write_text(CMAKE_UTILS)
            builder = build_skia.SkiaBuildScript()
            builder.platform = 'win'
            with mock.patch.object(build_skia, 'SKIA_SRC_DIR', Path(tmp)), \
                 contextlib.redirect_stdout(io.StringIO()):
                builder.patch_dawn_windows_arm64_target()
                patched = source.read_text()
                builder.patch_dawn_windows_arm64_target()
            self.assertEqual(patched, source.read_text(), 'a second run changes nothing')

        scope = {}
        exec(patched, scope)
        for target, flags in (('arm64', ['--target=arm64-pc-windows-msvc']), ('x64', [])):
            for machine, host in (('AMD64', 'x64'), ('ARM64', 'arm64')):
                with self.subTest(target=target, machine=machine), \
                     mock.patch.object(platform, 'machine', return_value=machine):
                    win_cxx = []
                    tools = scope['configure'](mock.Mock(is_clang=True, target_cpu=target), [],
                                               win_cxx, lambda *parts: '/'.join(parts))
                    self.assertEqual(flags, win_cxx)
                    self.assertEqual((f'{host}/rc.exe', f'{host}/mt.exe'), tools)


if __name__ == '__main__':
    unittest.main()

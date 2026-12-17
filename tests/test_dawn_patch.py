import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "apply_dawn_ios_visionos",
    REPO_ROOT / "patches" / "apply_dawn_ios_visionos.py",
)
dawn_patch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dawn_patch)


class DawnPatchCompatibilityTests(unittest.TestCase):
    def test_replace_once_rejects_upstream_drift(self):
        path = Path("third_party/dawn/BUILD.gn")
        with self.assertRaisesRegex(RuntimeError, "expected exactly one patch anchor"):
            dawn_patch.replace_once(path, "no expected token here", "anchor", "replacement")

    def test_replace_once_replaces_single_anchor(self):
        path = Path("third_party/dawn/BUILD.gn")
        self.assertEqual(
            "before replacement after",
            dawn_patch.replace_once(path, "before anchor after", "anchor", "replacement"),
        )

    def test_args_gni_declaration_survives_new_trailing_arguments(self):
        # Skia chrome/m158 third_party/dawn/args.gni: dawn_use_agility_sdk now
        # follows dawn_enable_vulkan, which broke an anchor on the closing brace.
        m158 = (
            "declare_args() {\n"
            "  # All of these are the same as Dawn's versions for backwards compatibility.\n"
            "  dawn_enable_d3d11 = false\n"
            "  dawn_enable_d3d12 = is_win\n"
            "  dawn_enable_opengles = false\n"
            "  dawn_enable_metal = is_mac || is_ios\n"
            "  dawn_enable_vulkan = is_linux || is_android\n"
            "  dawn_use_agility_sdk = false\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            dawn = Path(tmp) / "third_party" / "dawn"
            dawn.mkdir(parents=True)
            args_gni = dawn / "args.gni"
            args_gni.write_text(m158)
            # Only args.gni is under test: stop at the next file, BUILD.gn.
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(FileNotFoundError):
                dawn_patch.apply_patches(Path(tmp))
            patched = args_gni.read_text()
        self.assertEqual(1, patched.count('dawn_target_platform = ""'))
        self.assertIn("dawn_use_agility_sdk = false\n}", patched)
        self.assertTrue(patched.startswith('declare_args() {\n  # Target platform override'))


if __name__ == "__main__":
    unittest.main()

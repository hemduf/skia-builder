import importlib.util
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "publish_release_assets", REPO_ROOT / "tools" / "publish_release_assets.py"
)
publish = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publish)

MAC = "skia-build-mac-universal-gpu-release.zip"
IOS = "skia-build-ios-simulator-arm64-x86_64-gpu-release.zip"
XCFRAMEWORK = "Skia.xcframework.zip"


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def built(self, asset, content=b"package"):
        path = publish.artifact_path(self.directory, asset)
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
        return publish.sha256(path)

    def test_artifact_path_matches_download_artifact_layout(self):
        self.assertEqual(self.directory / "Skia.xcframework" / XCFRAMEWORK,
                         publish.artifact_path(self.directory, XCFRAMEWORK))

    def test_built_packages_publish_without_waiting_for_missing_ones(self):
        self.built(MAC)
        upload, unchanged, missing = publish.plan([MAC, IOS, XCFRAMEWORK], self.directory, {})
        self.assertEqual([MAC], upload)
        self.assertEqual([], unchanged)
        self.assertEqual([IOS, XCFRAMEWORK], missing)

    def test_identical_release_asset_is_left_in_place(self):
        digest = self.built(MAC)
        self.assertEqual(([], [MAC], []), publish.plan([MAC], self.directory, {MAC: digest}))

    def test_changed_or_undigested_release_asset_is_replaced(self):
        self.built(MAC, b"new build")
        self.assertEqual(([MAC], [], []), publish.plan([MAC], self.directory, {MAC: "0" * 64}))
        self.assertEqual(([MAC], [], []), publish.plan([MAC], self.directory, {MAC: None}))


class ReleaseDigestTests(unittest.TestCase):
    def test_reads_sha256_digests(self):
        release = {"assets": [
            {"name": MAC, "digest": "sha256:" + "a" * 64},
            {"name": IOS, "digest": None},
            {"name": XCFRAMEWORK},
        ]}
        self.assertEqual({MAC: "a" * 64, IOS: None, XCFRAMEWORK: None},
                         publish.release_digests(release))

    def test_new_release_has_no_assets(self):
        self.assertEqual({}, publish.release_digests({}))


class SummaryTests(unittest.TestCase):
    def test_missing_packages_are_called_out(self):
        text = publish.summarize([MAC], [], [IOS])
        self.assertIn(f"uploaded `{MAC}`", text)
        self.assertIn(f"**not built in this run** `{IOS}`", text)


if __name__ == "__main__":
    unittest.main()

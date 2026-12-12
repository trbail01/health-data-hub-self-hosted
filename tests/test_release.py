import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


builder = load("builder", ROOT / "tools/build_release.py")
installer = load("installer", ROOT / "install_rocky.py")


class ReleaseTests(unittest.TestCase):
    def test_valid_image_archive_is_accepted_without_source(self):
        backend = "ghcr.io/example/backend@sha256:" + "a" * 64
        analytics = "ghcr.io/example/analytics@sha256:" + "b" * 64
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "images.zip"
            builder.build(output, backend, analytics)
            extracted = Path(folder) / "release"
            with ZipFile(output) as archive:
                archive.extractall(extracted)
            with patch.object(installer.platform, "machine", return_value="x86_64"):
                self.assertTrue(installer.image_installation(extracted))
            with (
                patch.object(installer.platform, "machine", return_value="aarch64"),
                self.assertRaises(ValueError),
            ):
                installer.image_installation(extracted)
            with patch.object(installer, "HERE", extracted):
                self.assertTrue(installer.manifest_hash())
                (extracted / "compose.test.yaml").write_text("changed")
                with self.assertRaises(ValueError):
                    installer.manifest_hash()

    def test_source_manifest_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "source.zip"
            builder.build(output)
            with ZipFile(output) as archive:
                hashes = json.loads(archive.read("MANIFEST.json"))
                self.assertIn("backend/src/health_data_hub/api/app.py", hashes)
                self.assertIn("LICENSE", hashes)
                for name, digest in hashes.items():
                    self.assertEqual(
                        hashlib.sha256(archive.read(name)).hexdigest(), digest
                    )
                self.assertNotIn(".env", hashes)
            with self.assertRaises(FileExistsError):
                builder.build(output)

    def test_image_bundle_omits_source_and_builds(self):
        backend = "ghcr.io/example/backend@sha256:" + "a" * 64
        analytics = "ghcr.io/example/analytics@sha256:" + "b" * 64
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "images.zip"
            builder.build(output, backend, analytics)
            with ZipFile(output) as archive:
                self.assertFalse(
                    any(
                        n.startswith(("backend/", "analytics/"))
                        for n in archive.namelist()
                    )
                )
                compose = archive.read("compose.test.yaml").decode()
                self.assertNotIn("build:", compose)
                self.assertIn(backend, compose)
                self.assertIn(analytics, compose)
                lock = json.loads(archive.read("image-lock.json"))
                self.assertEqual(lock["platform"], "linux/amd64")
                self.assertEqual(lock["backend"], backend)

    def test_mutable_or_partial_image_references_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            for backend, analytics in (
                ("ghcr.io/example/backend:latest", "ghcr.io/example/analytics:latest"),
                ("ghcr.io/example/backend@sha256:" + "a" * 64, None),
            ):
                with self.assertRaises(ValueError):
                    builder.build(Path(folder) / "bad.zip", backend, analytics)

    def test_path_escape_rejected(self):
        for path in ("../private", "/etc/passwd", "C:/secret", "dir\\secret"):
            with self.assertRaises(ValueError):
                builder.read_payload(ROOT, path)

    def test_image_lock_mismatch_stops_installer(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "image-lock.json").write_text(
                json.dumps(
                    {
                        "platform": "linux/amd64",
                        "backend": "ghcr.io/a/b@sha256:" + "a" * 64,
                        "analytics": "ghcr.io/a/c@sha256:" + "b" * 64,
                    }
                )
            )
            (root / "compose.test.yaml").write_text("services: {}\n")
            with self.assertRaises(ValueError):
                installer.image_installation(root)

    def test_used_disks_rejected(self):
        base = {
            "type": "disk",
            "ro": False,
            "size": 107374182400,
            "mountpoints": [None],
        }
        for change, signature in (
            ({"children": [{"name": "/dev/sdb1"}]}, ""),
            ({"mountpoints": ["/"]}, ""),
            ({"ro": True}, ""),
            ({}, "xfs"),
        ):
            with self.assertRaises(ValueError):
                installer.require_blank_disk(dict(base, **change), signature)


if __name__ == "__main__":
    unittest.main()

import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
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
setup = load("setup", ROOT / "configure_test.py")
tokens = load("tokens", ROOT / "show_token.py")


class TokenTests(unittest.TestCase):
    def test_container_owner_can_display_explicit_configuration(self):
        output = io.StringIO()
        output.isatty = lambda: True
        with (
            patch.object(tokens.os, "geteuid", return_value=10001, create=True),
            patch("sys.argv", ["show_token.py", "read", "--config", "/run/runtime.json"]),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout", output),
            patch("builtins.input", return_value="yes"),
            patch.object(tokens, "read_token", return_value="a" * 64) as read,
        ):
            tokens.main()
        read.assert_called_once_with("read", config=Path("/run/runtime.json"))
        self.assertEqual(output.getvalue().splitlines(), ["Read-only bearer token:", "a" * 64])

    def test_explicit_config_needs_no_installer_state(self):
        path = Path("/run/runtime.json").absolute()
        with (
            patch.object(tokens.Path, "resolve", return_value=path),
            patch.object(tokens.Path, "stat", return_value=SimpleNamespace(st_mode=0o100400)),
            patch.object(tokens.Path, "read_text", return_value=json.dumps({"HEALTH_API_TOKEN": "a" * 64})),
        ):
            self.assertEqual(tokens.read_token("read", config=path), "a" * 64)

    def test_explicit_config_rejects_readable_permissions(self):
        path = Path("/run/runtime.json").absolute()
        with (
            patch.object(tokens.Path, "resolve", return_value=path),
            patch.object(tokens.Path, "stat", return_value=SimpleNamespace(st_mode=0o100644)),
            patch.object(tokens.Path, "read_text") as read,
            self.assertRaises(ValueError),
        ):
            tokens.read_token("read", config=path)
        read.assert_not_called()

    def test_displays_only_requested_credential(self):
        settings = {
            "HEALTH_API_TOKEN": "a" * 64,
            "HEALTH_API_SYNC_TOKEN": "b" * 64,
            "HEALTH_API_DATABASE_URL": "private-database-value",
        }
        for kind, expected in (("read", "a"), ("sync", "b")):
            output = io.StringIO()
            output.isatty = lambda: True
            with (
                patch.object(tokens.os, "geteuid", return_value=0, create=True),
                patch("sys.argv", ["show_token.py", kind]),
                patch("sys.stdin.isatty", return_value=True),
                patch("sys.stdout", output),
                patch("builtins.input", return_value="yes"),
                patch.object(tokens, "read_token", side_effect=lambda k: tokens.select_token(settings, k)),
            ):
                tokens.main()
            self.assertEqual(output.getvalue().splitlines(), [tokens.TOKENS[kind][0] + ":", expected * 64])

    def test_refuses_redirected_output_before_reading_secrets(self):
        with (
            patch.object(tokens.os, "geteuid", return_value=0, create=True),
            patch("sys.argv", ["show_token.py", "sync"]),
            patch("sys.stdin.isatty", return_value=True),
            patch("sys.stdout", io.StringIO()),
            patch("sys.stderr", io.StringIO()),
            patch.object(tokens, "read_token") as read,
            self.assertRaises(SystemExit),
        ):
            tokens.main()
        read.assert_not_called()


class PreferenceTests(unittest.TestCase):
    def test_yes_alone_does_not_allow_weather(self):
        args = SimpleNamespace(yes=True, dashboard_title=None, weather=None)
        with patch("builtins.input", side_effect=AssertionError):
            self.assertEqual(installer.preferences(args), ("Running Stats", False))

    def test_prompt_and_runtime_settings(self):
        args = SimpleNamespace(yes=False, dashboard_title=None, weather=None)
        for answer, enabled in [("", False), ("yes", True)]:
            with self.subTest(answer=answer), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                config = root / "config"
                config.mkdir()
                with patch("builtins.input", side_effect=["  Jo's Runs & Races  ", answer]):
                    title, weather = installer.preferences(args)
                with patch.object(setup.os, "chown", create=True):
                    setup.write_settings(root, "UTC", root, title, weather)
                analytics = json.loads((config / "analytics.json").read_text())
                ingest = json.loads((config / "ingest.json").read_text())
                env = (root / ".env").read_text()
                self.assertEqual(analytics["RUN_REPORT_TITLE"], "Jo's Runs & Races")
                self.assertNotIn("Jo's", env)
                self.assertEqual(ingest["WEATHER_ENRICHMENT_ENABLED"], str(enabled).lower())
                self.assertIn(f"WEATHER_NETWORK_INTERNAL={str(not enabled).lower()}\n", env)

    def test_reject_invalid_title_before_install(self):
        for title in ["x" * 101, "one\ntwo", "bad\x00title"]:
            with self.assertRaises(ValueError):
                installer.preferences(SimpleNamespace(yes=True, dashboard_title=title, weather=False))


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
            self.assertTrue((extracted / "show_token.py").is_file())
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
                extracted = Path(folder) / "extracted"
                archive.extractall(extracted)
            # Import from the archive so a forgotten asset in the allowlist fails
            # here, even when the source checkout still contains that asset.
            theme = load("bundled_themes", extracted / "analytics/running_report/themes.py")
            self.assertIn('<script id="dashboard-theme-script">', theme.THEME_SCRIPT)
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

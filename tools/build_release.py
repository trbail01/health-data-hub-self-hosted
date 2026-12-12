"""Build reviewed source or digest-locked image installation archives."""

import argparse
import hashlib
import json
import re
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
IMAGE_PATTERN = r"ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}"


def read_payload(root, relative):
    parts = PurePosixPath(relative)
    if (
        parts.is_absolute()
        or not parts.parts
        or any(p in {".", ".."} or ":" in p or "\\" in p for p in parts.parts)
    ):
        raise ValueError(f"Unsafe release path: {relative}")
    path = root
    for part in parts.parts:
        path = path / part
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError(f"Linked release path: {relative}")
    return path.read_bytes()


def build(output, backend_image=None, analytics_image=None, root=ROOT):
    if bool(backend_image) != bool(analytics_image):
        raise ValueError("Supply both image references or neither")
    version = (root / "VERSION").read_text().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[a-z0-9.]+)?", version):
        raise ValueError("Invalid release version")
    image_mode = backend_image is not None
    if image_mode and not all(
        re.fullmatch(IMAGE_PATTERN, image) for image in (backend_image, analytics_image)
    ):
        raise ValueError(
            "Prebuilt releases require GHCR image references pinned by SHA-256 digest"
        )
    paths = json.loads((root / "distribution-files.json").read_text())
    if len(paths) != len(set(paths)):
        raise ValueError("Duplicate release paths")
    payloads = {
        name: read_payload(root, name)
        for name in paths
        if not image_mode or not name.startswith(("backend/", "analytics/"))
    }
    if "MANIFEST.json" in payloads or "image-lock.json" in payloads:
        raise ValueError("Generated metadata names are reserved")
    if image_mode:
        compose = payloads["compose.test.yaml"].decode()
        compose = compose.replace("healthhub-backend:test", backend_image).replace(
            "healthhub-analytics:test", analytics_image
        )
        compose = (
            "\n".join(
                line
                for line in compose.splitlines()
                if not line.strip().startswith("build:")
            )
            + "\n"
        )
        payloads["compose.test.yaml"] = compose.encode()
        payloads["image-lock.json"] = (
            json.dumps(
                {
                    "version": version,
                    "platform": "linux/amd64",
                    "backend": backend_image,
                    "analytics": analytics_image,
                },
                indent=2,
            )
            + "\n"
        ).encode()
    manifest = {
        name: hashlib.sha256(data).hexdigest()
        for name, data in sorted(payloads.items())
    }
    payloads["MANIFEST.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", compression=ZIP_DEFLATED) as archive:
        for name, data in sorted(payloads.items()):
            archive.writestr(name, data)
    return hashlib.sha256(output.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backend-image")
    parser.add_argument("--analytics-image")
    args = parser.parse_args()
    digest = build(args.output, args.backend_image, args.analytics_image)
    print(f"{digest}  {args.output.name}")


if __name__ == "__main__":
    main()

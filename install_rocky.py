"""Guided fresh Rocky Linux 9 deployment using the private SSH-tunnel profile.

No credentials or health data are copied from another installation. Disk creation
requires a separate, exact confirmation. A failed run can resume saved stages.
"""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
FINGERPRINT = "060A61C51B558A7F742B77AAC52FEB6B621E9F35"


def image_installation(release):
    path = release / "image-lock.json"
    if not path.exists():
        return False
    lock = json.loads(path.read_text())
    if lock.get("platform") != "linux/amd64" or platform.machine() not in {
        "x86_64",
        "AMD64",
    }:
        raise ValueError("This image release supports x86_64/amd64 only")
    for key in ("backend", "analytics"):
        if not re.fullmatch(
            r"ghcr\.io/[a-z0-9._/-]+@sha256:[0-9a-f]{64}", lock.get(key, "")
        ):
            raise ValueError("Invalid digest-locked image release")
    compose = (release / "compose.test.yaml").read_text()
    if any(line.strip().startswith("build:") for line in compose.splitlines()):
        raise ValueError("Image release must not contain source build instructions")
    if not all(lock[key] in compose for key in ("backend", "analytics")):
        raise ValueError("Compose image references do not match the release lock")
    return True


def run(*command, capture=False, input_text=None):
    result = subprocess.run(
        command,
        check=True,
        text=True,
        input=input_text,
        stdout=subprocess.PIPE if capture else None,
    )
    return result.stdout.strip() if capture else ""


def data_path(value):
    path = Path(value)
    if (
        not re.fullmatch(r"/(?:srv|mnt)/[A-Za-z0-9_/-]+", value)
        or any(part in {".", ".."} for part in value.split("/"))
        or path.resolve() != path
    ):
        raise ValueError(
            "Use a non-symlink absolute directory under /srv or /mnt, without spaces"
        )
    return path


def manifest_hash():
    manifest = HERE / "MANIFEST.json"
    entries = json.loads(manifest.read_text())
    for name, expected in entries.items():
        path = HERE / name
        if (
            Path(name).is_absolute()
            or ".." in Path(name).parts
            or path.is_symlink()
            or not path.resolve().is_relative_to(HERE)
        ):
            raise ValueError("Unsafe release manifest path")
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Release file failed its checksum: {name}")
    return hashlib.sha256(manifest.read_bytes()).hexdigest()


def disk_inventory(disk):
    if not re.fullmatch(r"/dev/[A-Za-z0-9_-]+", disk):
        raise ValueError("Use a whole-disk device such as /dev/sdb or /dev/nvme1n1")
    result = json.loads(
        run(
            "lsblk",
            "--json",
            "--bytes",
            "--paths",
            "--output",
            "NAME,TYPE,SIZE,RO,MOUNTPOINTS",
            disk,
            capture=True,
        )
    )
    return result["blockdevices"][0]


def require_blank_disk(info, signatures, expected_bytes=None):
    if (
        info["type"] != "disk"
        or info.get("ro")
        or info.get("children")
        or any(info.get("mountpoints") or [])
        or signatures.strip()
    ):
        raise ValueError(
            "Refusing disk with partitions, holders, mounts, signatures or read-only state"
        )
    if expected_bytes is not None and int(info["size"]) != expected_bytes:
        raise ValueError("Disk capacity does not match the explicitly expected size")


def verify_blank(disk, expected_bytes):
    info = disk_inventory(disk)
    signatures = run(
        "wipefs", "--no-act", "--noheadings", "--output", "TYPE", disk, capture=True
    )
    require_blank_disk(info, signatures, expected_bytes)
    print(f"Blank disk: {disk}, {int(info['size']) // (1024**3)} GiB")


def preflight():
    if sys.platform != "linux" or os.geteuid() != 0:
        raise ValueError("Run with sudo on the target Rocky Linux server")
    release = dict(
        line.split("=", 1)
        for line in Path("/etc/os-release").read_text().splitlines()
        if "=" in line
    )
    if release.get("ID", "").strip('"') != "rocky" or not release.get(
        "VERSION_ID", ""
    ).strip('"').startswith("9."):
        raise ValueError("This installer has been scoped to Rocky Linux 9")
    if run("getenforce", capture=True) != "Enforcing":
        raise ValueError("Enable SELinux enforcing before installing")
    run("systemctl", "is-active", "--quiet", "firewalld")
    print("Host:", run("hostname", capture=True))
    run("lsblk", "-o", "NAME,SIZE,TYPE,FSTYPE,MOUNTPOINTS")
    run("df", "-h", "/")
    run("free", "-h")


def write_new(path, content, mode=0o644):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(descriptor, "w") as stream:
        stream.write(content)


def write_managed(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.is_symlink() or path.read_text() != content:
            raise ValueError(f"Existing configuration differs; review manually: {path}")
    else:
        write_new(path, content)


def prepare_storage(root, disk, expected_bytes, state, save):
    if root.is_mount():
        if disk and state.get("storage_uuid") is None:
            raise ValueError(
                "Requested disk formatting but data path is already mounted"
            )
    elif disk:
        verify_blank(disk, expected_bytes)
        if root.exists() and any(root.iterdir()):
            raise ValueError("Data directory is not empty")
        fstab = Path("/etc/fstab")
        if str(root) in fstab.read_text():
            raise ValueError(
                "Mount path already appears in fstab; inspect before continuing"
            )
        write_new(HERE / "fstab.before-healthhub", fstab.read_text(), 0o600)
        run("sfdisk", disk, input_text="label: gpt\n, , L\n")
        run("partprobe", disk)
        run("udevadm", "settle")
        partition = disk + ("p1" if disk[-1].isdigit() else "1")
        run("mkfs.xfs", "-L", "health-data", partition)
        uuid = run("blkid", "-s", "UUID", "-o", "value", partition, capture=True)
        if not re.fullmatch(r"[a-fA-F0-9-]+", uuid):
            raise ValueError("Filesystem UUID was not available")
        state["storage_uuid"] = uuid
        save()
        root.mkdir(mode=0o750, parents=True, exist_ok=True)
        with fstab.open("a") as stream:
            stream.write(
                f"\n# Health Data Hub data filesystem; required at boot.\nUUID={uuid} {root} xfs defaults,nodev,nosuid 0 0\n"
            )
        run("systemctl", "daemon-reload")
        run("mount", str(root))
    else:
        raise ValueError(
            "Mount the data filesystem first, or explicitly select a blank --disk"
        )
    if not root.is_mount():
        raise ValueError("Data directory is not a mount point")
    uuid = run("findmnt", "-n", "-o", "UUID", "--mountpoint", str(root), capture=True)
    if not uuid or (state.get("storage_uuid") and uuid != state["storage_uuid"]):
        raise ValueError("Mounted data filesystem UUID does not match installation")
    state["storage_uuid"] = uuid
    root.chmod(0o750)
    (root / "backups/postgresql").mkdir(mode=0o700, parents=True, exist_ok=True)
    (root / "backups").chmod(0o700)
    run("findmnt", "--verify", "--verbose")


def install_docker(root):
    # Do not remove another runtime or silently adopt an existing Docker host.
    if shutil.which("podman") or shutil.which("runc") and not shutil.which("dockerd"):
        raise ValueError(
            "Conflicting runtime found; review existing workloads before installing Docker"
        )
    key = HERE / ".docker-repository-key"
    run(
        "curl",
        "--fail",
        "--silent",
        "--show-error",
        "--location",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "https://download.docker.com/linux/rhel/gpg",
        "--output",
        str(key),
    )
    key_text = run(
        "gpg", "--batch", "--show-keys", "--with-colons", str(key), capture=True
    )
    fingerprint = next(
        line.split(":")[9] for line in key_text.splitlines() if line.startswith("fpr:")
    )
    if fingerprint != FINGERPRINT:
        raise ValueError(
            "Docker repository signing-key fingerprint changed; review before trusting"
        )
    run("rpm", "--import", str(key))
    run(
        "dnf",
        "config-manager",
        "--add-repo",
        "https://download.docker.com/linux/rhel/docker-ce.repo",
    )
    run(
        "dnf",
        "-y",
        "install",
        "docker-ce",
        "docker-ce-cli",
        "containerd.io",
        "docker-buildx-plugin",
        "docker-compose-plugin",
    )
    write_managed(
        Path("/etc/docker/daemon.json"),
        '{\n  "selinux-enabled": true,\n  "log-driver": "local"\n}\n',
    )
    write_managed(
        Path("/etc/systemd/system/docker.service.d/health-data-storage.conf"),
        f"[Unit]\nRequiresMountsFor={root}\nAssertPathIsMountPoint={root}\n",
    )
    run("restorecon", "-RF", "/etc/docker", "/etc/systemd/system/docker.service.d")
    run("dockerd", "--validate", "--config-file=/etc/docker/daemon.json")
    run("systemctl", "daemon-reload")
    run("systemctl", "enable", "--now", "docker")
    run("docker", "compose", "version")
    run("docker", "run", "--rm", "hello-world")


def preferences(args):
    from configure_test import DEFAULT_TITLE, dashboard_title

    title = args.dashboard_title
    if title is None and not args.yes:
        title = input(f"Dashboard title [{DEFAULT_TITLE}]: ")
    title = dashboard_title(title or DEFAULT_TITLE)
    weather = args.weather
    if weather is None and not args.yes:
        print("Weather after ZIP imports sends workout coordinates, dates and times to Open-Meteo.")
        answer = input("Allow these requests for eligible workouts? [y/N]: ").strip().lower()
        if answer not in ("", "n", "no", "y", "yes"):
            raise ValueError("Answer yes or no for weather enrichment")
        weather = answer in ("y", "yes")
    return title, bool(weather)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify bundle and host without changing either",
    )
    parser.add_argument("--data-root")
    parser.add_argument("--timezone")
    parser.add_argument("--dashboard-title", help="Page title and heading (default: Running Stats)")
    parser.add_argument(
        "--weather", action=argparse.BooleanOptionalAction, default=None,
        help="Allow sending workout coordinates, dates and times to Open-Meteo after ZIP imports (default: off)",
    )
    parser.add_argument(
        "--disk", help="Optional blank whole disk to partition and format"
    )
    parser.add_argument(
        "--confirm-erase", help="Must exactly match --disk; never implied by --yes"
    )
    parser.add_argument("--expected-disk-bytes", type=int)
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Accept installation summary, not disk erasure",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Continue a previous attempt without replacing secrets",
    )
    args = parser.parse_args()
    preflight()
    bundle_hash = manifest_hash()
    use_images = image_installation(HERE)
    if args.check:
        print("Release checksums and host checks passed. No changes made.")
        return
    state_path = HERE / "installer-state.json"
    if state_path.exists():
        if not args.resume or state_path.is_symlink():
            raise ValueError(
                "Installation state exists; use --resume to continue this exact release"
            )
        state = json.loads(state_path.read_text())
        if state["manifest_sha256"] != bundle_hash:
            raise ValueError(
                "Release changed; upgrades require a separate reviewed procedure"
            )
        for name, value in (
            ("data_root", args.data_root),
            ("timezone", args.timezone),
            ("dashboard_title", args.dashboard_title),
            ("weather", args.weather),
            ("disk", args.disk),
        ):
            if value is not None and value != state[name]:
                raise ValueError(f"Cannot change {name} on resume")
    else:
        if args.resume:
            raise ValueError("No installation state to resume")
        root_text = (
            args.data_root
            or input("Mounted data directory [/srv/health-data-hub]: ").strip()
            or "/srv/health-data-hub"
        )
        root = data_path(root_text)
        timezone = args.timezone or input("IANA timezone [UTC]: ").strip() or "UTC"
        ZoneInfo(timezone)
        disk = args.disk
        if not root.is_mount() and not disk and not args.yes:
            disk = (
                input(
                    "Blank disk to format (e.g. /dev/sdb), or Enter to stop: "
                ).strip()
                or None
            )
        if disk:
            verify_blank(disk, args.expected_disk_bytes)
            if args.confirm_erase != disk and (
                args.yes
                or input(f"Type ERASE {disk} to create the data filesystem: ")
                != f"ERASE {disk}"
            ):
                raise ValueError("Disk formatting was not confirmed")
        elif not root.is_mount():
            raise ValueError("No mounted data filesystem selected")
        if (root / "config").exists() or (HERE / ".env").exists():
            raise ValueError(
                "Existing application configuration found; refusing to adopt or overwrite"
            )
        if shutil.which("docker") or Path("/etc/docker/daemon.json").exists():
            raise ValueError(
                "This fresh-host installer will not adopt an existing Docker installation"
            )
        title, weather = preferences(args)
        print(
            f"Install private test stack: data={root}, timezone={timezone}, disk={disk or 'existing mount'}"
        )
        print(f"Dashboard title: {title}")
        print("ZIP import weather: " + ("send coordinates, dates and times to Open-Meteo" if weather else "off"))
        print(
            "Access: SSH tunnel; no LAN application ports. Secrets generated here. iOS is separate."
        )
        print(
            "Docker images use OS-disk storage. Database/imports/reports use the data mount."
        )
        print("Backups on this disk alone do not protect against disk loss.")
        if (
            not args.yes
            and input("Proceed with host setup and application deployment? [yes/no]: ")
            != "yes"
        ):
            raise ValueError("Installation not confirmed")
        state = {
            "manifest_sha256": bundle_hash,
            "data_root": str(root),
            "timezone": timezone,
            "dashboard_title": title,
            "weather": weather,
            "disk": disk,
            "expected_disk_bytes": args.expected_disk_bytes,
            "completed": [],
        }
        write_new(state_path, json.dumps(state, indent=2) + "\n", 0o600)
    root = data_path(state["data_root"])

    def save():
        temp = state_path.with_suffix(".tmp")
        with temp.open("w") as stream:
            json.dump(state, stream, indent=2)
        temp.chmod(0o600)
        temp.replace(state_path)

    def stage(name, action):
        if name in state["completed"]:
            print(f"Already completed: {name}", flush=True)
            return
        print(f"Starting: {name}", flush=True)
        action()
        state["completed"].append(name)
        save()

    os.chdir(HERE)
    stage(
        "host-packages",
        lambda: run(
            "dnf",
            "-y",
            "install",
            "dnf-plugins-core",
            "curl",
            "gnupg2",
            "xfsprogs",
            "parted",
            "util-linux",
            "python3",
            "tzdata",
        ),
    )
    stage(
        "storage",
        lambda: prepare_storage(
            root, state["disk"], state["expected_disk_bytes"], state, save
        ),
    )
    # Check this even on resume before starting containers.
    if (
        not root.is_mount()
        or run("findmnt", "-n", "-o", "UUID", "--mountpoint", str(root), capture=True)
        != state["storage_uuid"]
    ):
        raise ValueError("Required data filesystem is absent or changed")
    stage("docker", lambda: install_docker(root))
    from configure_test import configure

    stage("configuration", lambda: configure(
        root, state["timezone"], HERE, title=state["dashboard_title"], weather=state["weather"]
    ))
    compose = ["docker", "compose", "-f", str(HERE / "compose.test.yaml")]
    run(*compose, "config", "--quiet")
    stage(
        "images",
        lambda: (
            run(*compose, "--profile", "admin", "--profile", "tools", "pull")
            if use_images
            else run(*compose, "build")
        ),
    )
    run(*compose, "up", "-d", "--wait", "--wait-timeout", "180", "db")
    stage(
        "database",
        lambda: run(*compose, "--profile", "admin", "run", "--rm", "initialize"),
    )
    run(*compose, "up", "-d", "--wait", "--wait-timeout", "300")
    run(
        *compose,
        "exec",
        "-T",
        "api",
        "python",
        "/app/runtime.py",
        "python",
        "/app/smoke_test.py",
    )
    run(*compose, "ps")
    state["healthy"] = True
    save()
    print(
        "Installation verified. Credentials remain only in protected host configuration."
    )
    print(
        "On your computer: ssh -N -L 28080:127.0.0.1:18080 -L 28000:127.0.0.1:18000 USER@SERVER"
    )
    print("Then open http://localhost:28080/ and http://localhost:28000/health")
    print("To view one API token in a private terminal, run:")
    print(f"  Read-only:    sudo python3 {HERE / 'show_token.py'} read")
    print(f"  Workout sync: sudo python3 {HERE / 'show_token.py'} sync")
    print("Before entering tokens on a phone, verify the app targets your own HTTPS server.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError) as error:
        print(f"Setup stopped: {error}", file=sys.stderr)
        print(
            "Existing data and credentials were not reset. Inspect the failed stage before --resume.",
            file=sys.stderr,
        )
        sys.exit(1)

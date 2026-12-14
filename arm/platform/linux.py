"""Linux platform backend implementation."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import threading
from pathlib import Path
from subprocess import CalledProcessError
from typing import Iterator, Optional

try:
    import pyudev
except ImportError:
    pyudev = None  # type: ignore[assignment]

from arm.platform.base import (
    CDS,
    DiscEvent,
    DiscInfo,
    HwEncoderCapabilities,
    OpticalDriveInfo,
)
from arm.ripper.ProcessHandler import arm_subprocess

_CDROM_DRIVE_STATUS = 0x5326
_NON_OPTICAL_RE = re.compile(r"hd[a-j]|sd[a-j]|loop\d|nvme\d")
_SR_DEV_RE = re.compile(r"^/dev/sr\d+$")


def _decode_udev(value: Optional[str]) -> str:
    """Decode udev encoded strings (e.g. \\x20) safely."""
    if isinstance(value, str):
        return bytes(value, encoding="utf-8").decode("unicode_escape")
    if value is None:
        return ""
    return str(value).strip()


def _udev_bool(value: Optional[str]) -> bool:
    """Convert a udev boolean property ('0', '1', None, '') to bool."""
    if value in (None, "", "unknown"):
        return False
    try:
        return bool(int(value))
    except (ValueError, TypeError):
        return False


def _is_optical_device(devnode: str, properties: object) -> bool:
    """Return True if a udev block device looks like an optical drive."""
    get_prop = getattr(properties, "get", None)
    if get_prop is None:
        return bool(_SR_DEV_RE.match(devnode))
    return bool(
        get_prop("ID_TYPE") == "cd"
        or get_prop("ID_CDROM") == "1"
        or _SR_DEV_RE.match(devnode)
    )


class LinuxPlatform:
    """Linux/Docker implementation of PlatformBackend."""

    def list_optical_drives(self) -> list[OpticalDriveInfo]:
        """Discover currently attached optical drives via pyudev."""
        if pyudev is None:
            return []

        drives: list[OpticalDriveInfo] = []
        context = pyudev.Context()
        for device in context.list_devices(subsystem="block"):
            try:
                devnode = device.device_node
                if not devnode:
                    continue
                if devnode.startswith("/dev/loop") or devnode.startswith("/dev/nvme"):
                    continue
                if not _is_optical_device(devnode, device.properties):
                    continue

                props = device.properties
                drives.append(
                    OpticalDriveInfo(
                        devpath=devnode,
                        raw_devpath=devnode,
                        mountpoint=None,
                        maker=_decode_udev(props.get("ID_VENDOR_ENC") or ""),
                        model=_decode_udev(props.get("ID_MODEL_ENC") or ""),
                        serial=props.get("ID_SERIAL_SHORT") or "",
                        connection=props.get("ID_BUS") or "",
                        read_cd=_udev_bool(props.get("ID_CDROM_CD")),
                        read_dvd=_udev_bool(props.get("ID_CDROM_DVD")),
                        read_bd=_udev_bool(props.get("ID_CDROM_BD")),
                        firmware=props.get("ID_REVISION") or "",
                        location=props.get("ID_PATH") or "",
                        mdisc=None,
                        serial_id=props.get("ID_SERIAL") or "",
                    )
                )
            except Exception as err:
                logging.error("Error processing device %s: %s", device, err, exc_info=True)
        return drives

    def get_tray_status(self, devpath: str) -> CDS:
        """Query optical drive tray/disc status via Linux CDROM_DRIVE_STATUS ioctl."""
        try:
            import fcntl
        except ImportError:
            return CDS.NO_INFO

        try:
            disk_check = os.open(devpath, os.O_RDONLY | os.O_NONBLOCK)
        except FileNotFoundError as err:
            logging.critical("Possibly Stale Mount Points detected: '%s'", err)
            return CDS.NO_INFO
        except TypeError as err:
            logging.critical("Possible Database Inconsistency for %s: '%s'", devpath, err)
            return CDS.NO_INFO
        except OSError as err:
            if _NON_OPTICAL_RE.search(devpath):
                logging.critical("The device '%s' is not an optical drive", devpath)
                return CDS.NO_INFO
            if "No such device or address" in str(err):
                logging.critical("Drive Mount Path does not exist: '%s'", err)
                return CDS.NO_INFO
            raise

        try:
            return CDS(fcntl.ioctl(disk_check, _CDROM_DRIVE_STATUS, 0))
        except (OSError, ValueError) as err:
            logging.warning("Failed to check status for '%s': %s", devpath, err)
            return CDS.NO_INFO
        finally:
            os.close(disk_check)

    def probe_disc(self, devpath: str) -> DiscInfo:
        """Probe inserted disc properties via pyudev."""
        info = DiscInfo(devpath=devpath, raw_devpath=devpath)
        if not devpath or pyudev is None:
            if pyudev is None:
                logging.debug("pyudev not available; skipping udev parsing")
            return info

        context = pyudev.Context()
        device = pyudev.Devices.from_device_file(context, devpath)
        for key, value in device.items():
            logging.debug("pyudev: %s: %s", key, value)
            if key == "ID_FS_LABEL":
                info.label = value
                if value == "iso9660":
                    info.disctype = "data"
            elif key == "ID_CDROM_MEDIA_BD":
                info.disctype = "bluray"
            elif key == "ID_CDROM_MEDIA_DVD":
                info.disctype = "dvd"
            elif key == "ID_CDROM_MEDIA_TRACK_COUNT_AUDIO":
                info.disctype = "music"
            elif key == "ID_FS_TYPE":
                info.fs_type = value
        return info

    @staticmethod
    def _find_mount(devpath: str) -> Optional[Path]:
        """Find existing readable mountpoint for devpath using findmnt."""
        output = arm_subprocess(["findmnt", "--json", devpath])
        if not output:
            return None
        mountpoints = json.loads(output)
        for mountpoint in mountpoints.get("filesystems", []):
            target = mountpoint.get("target")
            if target and os.access(target, os.R_OK):
                return Path(target)
        return None

    def ensure_mounted(self, devpath: str) -> Optional[Path]:
        """Return existing mountpoint for devpath, or mount via mount --source."""
        if existing := self._find_mount(devpath):
            return existing
        arm_subprocess(["mount", "--source", devpath])
        return self._find_mount(devpath)

    def unmount_for_raw_access(self, devpath: str, force: bool = False) -> None:
        """Unmount filesystem without ejecting."""
        cmd = ["umount", "-f", devpath] if force else ["umount", devpath]
        arm_subprocess(cmd)

    def eject(self, devpath: str, mode: str = "eject") -> bool:
        """Control the optical drive tray via eject(1)."""
        methods = {
            "eject": [],
            "close": ["--trayclose"],
            "toggle": ["--traytoggle"],
        }
        if mode not in methods:
            raise ValueError(f"Unsupported eject mode: {mode!r}")

        cmd = ["eject", "--verbose", "--cdrom", "--scsi"] + methods[mode] + [devpath]
        try:
            arm_subprocess(cmd, check=True)
        except CalledProcessError as err:
            logging.error("Failed to %s drive '%s': %s", mode, devpath, err.stderr)
            return False
        return True

    def resolve_makemkv_binary(self) -> Optional[Path]:
        """Locate makemkvcon on PATH."""
        path = shutil.which("makemkvcon")
        return Path(path) if path else None

    def resolve_makemkv_disc_arg(self, devpath: str) -> str:
        """Map a Linux device path to MakeMKV's dev:<path> argument."""
        if devpath.startswith(("dev:", "disc:")):
            return devpath
        return f"dev:{devpath}"

    def makemkv_settings_path(self) -> Path:
        """Return /home/arm/.MakeMKV/settings.conf in container/service setups, else ~/.MakeMKV/settings.conf."""
        arm_home = Path("/home/arm")
        try:
            if arm_home.is_dir():
                return arm_home / ".MakeMKV" / "settings.conf"
        except OSError:
            pass
        return Path.home() / ".MakeMKV" / "settings.conf"

    def detect_hw_encoders(self, handbrake_cli: str, ffmpeg_cli: str) -> HwEncoderCapabilities:
        """Probe HandBrakeCLI for NVENC, QSV, and VCN support."""
        del ffmpeg_cli
        caps = HwEncoderCapabilities()
        try:
            output = arm_subprocess(["nice", handbrake_cli], check=True)
        except CalledProcessError:
            return caps

        text = str(output)
        if re.search(r"nvenc: version ([0-9\\.]+) is available", text):
            caps.nvenc = True
        if re.search(r"qsv:\sis(.*?)available\son", text):
            caps.qsv = True
        if re.search(r"vcn:\sis(.*?)available\son", text):
            caps.vcn = True
        return caps

    @contextlib.contextmanager
    def inhibit_sleep(self, reason: str) -> Iterator[None]:
        """No-op sleep inhibitor on Linux."""
        del reason
        yield

    def syslog_address(self) -> Optional[str]:
        """Return /dev/log syslog socket path."""
        return "/dev/log"

    def watch_drives(self, stop_event: threading.Event) -> Iterator[DiscEvent]:
        """Yield block-subsystem optical drive events via pyudev until stop_event is set."""
        if pyudev is None:
            return

        context = pyudev.Context()
        monitor = pyudev.Monitor.from_netlink(context)
        monitor.filter_by(subsystem="block")
        while not stop_event.is_set():
            device = monitor.poll(timeout=1.0)
            if device is None:
                continue
            devnode = device.device_node
            if not devnode or not _is_optical_device(devnode, device.properties):
                continue
            yield DiscEvent(
                event_type=device.action or "change",
                devpath=devnode,
                raw_devpath=devnode,
                volume_name=device.properties.get("ID_FS_LABEL") or "",
            )

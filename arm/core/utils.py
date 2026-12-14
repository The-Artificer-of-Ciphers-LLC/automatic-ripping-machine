"""Standalone core utilities for ARM (no Flask/arm.ui dependency)."""
from __future__ import annotations

import contextlib
import logging
import os
import re
import socket
import sys

import psutil

logger = logging.getLogger(__name__)


def get_local_ip() -> str:
    """Return the primary non-loopback IPv4 address using stdlib sockets, or '127.0.0.1'."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def clean_for_filename(string: str) -> str:
    """Clean up a string for safe use in a filename."""
    string = re.sub(r"\[(.*?)]", "", string)
    string = re.sub(r"\s+", "-", string)
    string = string.replace(" : ", " - ")
    string = string.replace(":", "-")
    string = string.replace("&", "and")
    string = string.replace("\\", " - ")
    string = string.replace(" ", " - ")
    string = string.strip()
    return re.sub(r"[^\w.() -]", "", string)


def terminate_process_tree(pid: int | None, timeout: float = 5.0) -> None:
    """Terminate the process for ``pid`` and all of its recursive children."""
    if pid is None:
        logger.warning("PID not found for job.")
        return
    try:
        job_process = psutil.Process(pid)
        # Collect children before the parent dies so they don't get re-parented
        processes = job_process.children(recursive=True) + [job_process]
        for process in processes:
            with contextlib.suppress(psutil.NoSuchProcess):
                process.terminate()
        _, alive = psutil.wait_procs(processes, timeout=timeout)
        for process in alive:
            logger.warning("Process %s did not exit after SIGTERM, killing it.", process.pid)
            with contextlib.suppress(psutil.NoSuchProcess):
                process.kill()
    except psutil.NoSuchProcess:
        logger.warning("Process id %s was not found. Job has already been terminated.", pid)
    except psutil.AccessDenied as err:
        message = f"Access denied abandoning job: {pid}!"
        logger.error(message)
        raise ValueError(message) from err
    else:
        logger.debug("Job with PID %s was terminated.", pid)


def _macos_foundation_volume_space(path: str) -> tuple[int, int] | None:
    """Query macOS Foundation for (total_bytes, important_available_bytes) including APFS purgeable space."""
    try:
        from Foundation import (
            NSURL,
            NSURLVolumeAvailableCapacityForImportantUsageKey,
            NSURLVolumeTotalCapacityKey,
        )
    except ImportError:
        return None

    url = NSURL.fileURLWithPath_(os.path.abspath(path))
    ok_total, total, _ = url.getResourceValue_forKey_error_(None, NSURLVolumeTotalCapacityKey, None)
    ok_avail, avail, _ = url.getResourceValue_forKey_error_(
        None, NSURLVolumeAvailableCapacityForImportantUsageKey, None
    )
    if not (ok_total and ok_avail) or total is None or avail is None:
        return None
    total_int = int(total)
    avail_int = int(avail)
    if total_int <= 0 or avail_int <= 0:
        return None
    return total_int, avail_int


def get_volume_space(path: str | os.PathLike[str]) -> tuple[int, int, float]:
    """Return ``(total_bytes, available_bytes, used_percent)`` for ``path``."""
    target = os.fspath(path)
    usage = psutil.disk_usage(target)
    if sys.platform == "darwin":
        mac_space = _macos_foundation_volume_space(target)
        if mac_space is not None:
            total_bytes, important_avail = mac_space
            avail_bytes = min(total_bytes, max(important_avail, int(usage.free)))
            used_bytes = max(0, total_bytes - avail_bytes)
            percent = round((used_bytes / total_bytes) * 100.0, 1) if total_bytes > 0 else 0.0
            return total_bytes, avail_bytes, percent
    return int(usage.total), int(usage.free), float(usage.percent)

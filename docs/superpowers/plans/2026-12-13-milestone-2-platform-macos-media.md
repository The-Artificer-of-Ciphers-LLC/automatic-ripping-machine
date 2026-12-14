# Milestone 2: Platform Abstraction & Full macOS Media Support Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Introduce `arm/platform/` (`LinuxPlatform` + `MacOSPlatform`) and deliver native macOS ripping/transcoding for DVD, Blu-ray/UHD 4K, Audio CD, and Data/ISO with Apple Silicon optimization, per-drive locking, and structured progress persistence.

**Architecture:** Define a `PlatformBackend` `Protocol` in `arm/platform/base.py`. Extract existing Linux `pyudev`/`ioctl`/`mount`/`eject` logic into `LinuxPlatform` and implement `MacOSPlatform` using `ioreg`, `diskutil -plist`, `drutil`, `MakeMKV.app`, Apple VideoToolbox, `caffeinate`, and native Python Audio CD + Data ISO pipelines. Wire per-drive `fcntl.flock` and `JobProgressReporter` into the ripper.

**Tech Stack:** Python 3.9–3.12, `plistlib`, `fcntl`, `subprocess`, `discid`, `musicbrainzngs`, `mutagen`, `MakeMKV.app`, `HandBrakeCLI` (VideoToolbox), `ffmpeg` (VideoToolbox), `cd-paranoia`, `flac`, `lame`, `dd`, `hdiutil`.

**Spec:** [2026-12-13-macos-support-design.md](file:///Users/trekkie/projects/automatic-ripping-machine/docs/superpowers/specs/2026-12-13-macos-support-design.md)

## Global Constraints

- Python `3.9`–`3.12` (`from __future__ import annotations`); `flake8 . --max-complexity=15 --max-line-length=120`.
- Zero Linux/Docker regression: `LinuxPlatform` preserves all existing Linux/Docker behavior.
- Never run Rosetta 2 for `HandBrakeCLI`/`ffmpeg` on Apple Silicon; verify native `arm64` execution.
- Never use `eject` when only filesystem unmount (`diskutil unmountDisk`) is needed before raw `/dev/rdiskN` reads.

## Review Focus

- `dd` or `cd-paranoia` failing with `Resource busy` when macOS automounts the disc: `unmount_for_raw_access` must run `diskutil unmountDisk [force]` (not `eject`) before raw `/dev/rdiskN` access (pinned in Tasks 3, 6, 7).
- GNU `status=progress` in `DATA_RIP_PARAMETERS` crashing BSD `dd` on macOS: macOS Data ISO ripper must filter GNU-only `status=progress` and warn cleanly (pinned in Task 7).
- Multiple optical drives connected on macOS: `resolve_makemkv_disc_arg` must match `/dev/rdiskN` to the exact `disc:<idx>` from `makemkvcon` `DRV:` / `f --list` output (pinned in Task 4).
- Audio CD with no MusicBrainz match or missing Cover Art Archive image: `audio_native.py` must fall back to `"Unknown Artist"` / `"Unknown Album"` and complete ripping/tagging without failing (pinned in Task 6).
- Duplicate disc-insertion events racing before DB commit: per-drive `fcntl.flock` must reject the second worker cleanly before creating a duplicate `Job` row (pinned in Task 8).

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `arm/platform/__init__.py` | Create | `get_platform()` factory |
| `arm/platform/base.py` | Create | `PlatformBackend` Protocol, `CDS`, `OpticalDriveInfo`, `DiscInfo`, `HwEncoderCapabilities`, `DiscEvent` |
| `arm/platform/linux.py` | Create | `LinuxPlatform` wrapping `pyudev`, `ioctl 0x5326`, `findmnt`/`mount`/`umount`, `eject`, `/dev/log`, QSV/NVENC/VCN |
| `arm/platform/macos.py` | Create | `MacOSPlatform` (`ioreg`, `diskutil -plist`, `drutil`, `MakeMKV.app`, VideoToolbox, `caffeinate`) |
| `arm/ripper/makemkv_key.py` | Create | Pure-Python MakeMKV beta/perma key updater targeting `platform.makemkv_settings_path()` |
| `arm/ripper/audio_native.py` | Create | Native `arm64` Python Audio CD ripper (`cd-paranoia` + `flac`/`lame`/`ffmpeg` + `mutagen`) |
| `arm/core/locks.py` | Create | Per-drive advisory `fcntl.flock` context manager |
| `arm/core/progress.py` | Create | `JobProgressReporter` persisting `stage`, `progress_percent`, `eta`, `current_track` to SQLite WAL |
| `arm/models/job.py`, `arm/models/system_drives.py`, `arm/ui/settings/DriveUtils.py`, `arm/ripper/*.py`, `arm/ui/json_api.py` | Modify | Wire all OS calls through `get_platform()`, `makemkv_key`, `audio_native`, `locks`, and `JobProgressReporter` |

---

### Task 1: Platform Protocol & Factory (`arm/platform/base.py`, `arm/platform/__init__.py`)

**Files:**
- Create: `arm/platform/__init__.py`, `arm/platform/base.py`
- Test: `test/unittest/test_platform_base.py`

**Interfaces:**
- Produces:
  - `CDS` (`IntEnum`: `NO_INFO=0`, `NO_DISC=1`, `TRAY_OPEN=2`, `DRIVE_NOT_READY=3`, `DISC_OK=4`)
  - `OpticalDriveInfo`, `DiscInfo`, `HwEncoderCapabilities`, `DiscEvent` dataclasses
  - `PlatformBackend` (`typing.Protocol`)
  - `get_platform(platform_name: str | None = None) -> PlatformBackend`

- [ ] **Step 1: Write the failing test**

```python
def test_get_platform_selects_backend(monkeypatch):
    from arm.platform import get_platform
    from arm.platform.base import PlatformBackend
    backend = get_platform("darwin")
    assert isinstance(backend, PlatformBackend)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_platform_base.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'arm.platform'`

- [ ] **Step 3: Implement `arm/platform/base.py` and `arm/platform/__init__.py`**
Define the dataclasses, `CDS`, `PlatformBackend` Protocol, and lazy `get_platform()` selector.

- [ ] **Step 4: Run test + flake8 to verify it passes**

Run: `pytest test/unittest/test_platform_base.py -v && flake8 arm/platform --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/platform test/unittest/test_platform_base.py
git commit -m "feat(platform): define PlatformBackend protocol and platform factory"
```

---

### Task 2: `LinuxPlatform` Backend & Ripper/Model Wiring

**Files:**
- Create: `arm/platform/linux.py`
- Modify: `arm/models/job.py`, `arm/models/system_drives.py`, `arm/ui/settings/DriveUtils.py`, `arm/ripper/identify.py`, `arm/ripper/main.py`, `arm/ripper/logger.py`
- Test: `test/unittest/test_platform_linux.py`

**Interfaces:**
- Consumes: `arm/platform/base.py`
- Produces: `LinuxPlatform` implementing `PlatformBackend` (preserving `pyudev`, `ioctl 0x5326`, `findmnt`/`mount --source`/`umount`, `eject`, `/dev/log`, `shutil.which("makemkvcon")`, `~/.MakeMKV/settings.conf`, QSV/NVENC/VCN).

- [ ] **Step 1: Write the failing test**

```python
def test_linux_platform_syslog_and_makemkv_paths():
    from arm.platform.linux import LinuxPlatform
    p = LinuxPlatform()
    assert p.syslog_address() == "/dev/log"
    assert str(p.makemkv_settings_path()).endswith(".MakeMKV/settings.conf")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_platform_linux.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'arm.platform.linux'`

- [ ] **Step 3: Implement `LinuxPlatform` and wire `job.py`, `system_drives.py`, `DriveUtils.py`, `identify.py`, `main.py`, `logger.py` to `get_platform()`**

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_platform_linux.py test/unittest/test_ripper_main_empty_drive.py test/unittest/test_ripper_main_failures.py -v && flake8 arm/platform arm/models arm/ripper arm/ui/settings/DriveUtils.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/platform/linux.py arm/models arm/ui/settings/DriveUtils.py arm/ripper test/unittest/test_platform_linux.py
git commit -m "refactor(linux): extract LinuxPlatform backend and wire ripper/models to PlatformBackend"
```

---

### Task 3: `MacOSPlatform` Drive Discovery, Mount/Unmount, Eject & Sleep (`arm/platform/macos.py`)

**Files:**
- Create: `arm/platform/macos.py`
- Test: `test/unittest/test_platform_macos.py`

**Interfaces:**
- Consumes: `plistlib`, `subprocess` (`ioreg`, `diskutil`, `drutil`, `caffeinate`), `arm/platform/base.py`
- Produces:
  - `MacOSPlatform` implementing `PlatformBackend`
  - `normalize_device_path(devpath: str) -> tuple[str, str]` (returns `(block_dev, raw_dev)`, e.g. `("/dev/disk2", "/dev/rdisk2")`)

- [ ] **Step 1: Write the failing tests**

```python
def test_macos_normalize_device_paths_and_syslog():
    from arm.platform.macos import MacOSPlatform, normalize_device_path
    assert normalize_device_path("disk2") == ("/dev/disk2", "/dev/rdisk2")
    assert normalize_device_path("/dev/rdisk3") == ("/dev/disk3", "/dev/rdisk3")
    assert MacOSPlatform().syslog_address() is None

def test_macos_unmount_uses_unmountdisk_not_eject(monkeypatch):
    from arm.platform.macos import MacOSPlatform
    calls = []
    monkeypatch.setattr("subprocess.run", lambda cmd, **kw: calls.append(cmd) or type("R", (), {"returncode": 0})())
    MacOSPlatform().unmount_for_raw_access("/dev/disk2", force=True)
    assert calls == [["diskutil", "unmountDisk", "force", "/dev/disk2"]]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_platform_macos.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'arm.platform.macos'`

- [ ] **Step 3: Implement `MacOSPlatform` (`ioreg` + `diskutil info -plist` + `drutil status` + `diskutil unmountDisk`/`eject` + `caffeinate -is -w <pid>`)**

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_platform_macos.py -v && flake8 arm/platform/macos.py test/unittest/test_platform_macos.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/platform/macos.py test/unittest/test_platform_macos.py
git commit -m "feat(macos): implement MacOSPlatform drive discovery, mount/eject, and caffeinate"
```

---

### Task 4: Cross-Platform MakeMKV Resolution & Pure-Python Key Updater

**Files:**
- Create: `arm/ripper/makemkv_key.py`
- Modify: `arm/ripper/makemkv.py`, `arm/platform/macos.py`
- Test: `test/unittest/test_makemkv_macos.py`

**Interfaces:**
- Consumes: `arm/platform/` (`resolve_makemkv_binary`, `resolve_makemkv_disc_arg`, `makemkv_settings_path`)
- Produces:
  - `update_makemkv_key(settings_path: Path, perma_key: str = "") -> bool` (replaces `scripts/update_key.sh` without GNU `grep -oP` or `sed -i`)

- [ ] **Step 1: Write the failing tests**

```python
def test_update_makemkv_key_writes_macos_settings_conf(tmp_path):
    from arm.ripper.makemkv_key import update_makemkv_key
    conf = tmp_path / "settings.conf"
    assert update_makemkv_key(conf, perma_key="T-TEST-KEY") is True
    assert 'app_Key = "T-TEST-KEY"' in conf.read_text()

def test_macos_resolve_makemkv_disc_arg_maps_rdisk_to_disc_index(monkeypatch):
    from arm.platform.macos import MacOSPlatform
    drv_output = 'DRV:0,2,999,0,"BD-RE HL-DT-ST","","/dev/rdisk2"\nDRV:1,2,999,0,"DVD-ROM","","/dev/rdisk4"\n'
    monkeypatch.setattr("subprocess.check_output", lambda *a, **kw: drv_output.encode())
    assert MacOSPlatform().resolve_makemkv_disc_arg("/dev/disk4") == "disc:1"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_makemkv_macos.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `arm/ripper/makemkv_key.py` and update `arm/ripper/makemkv.py` + `MacOSPlatform`**
In `makemkv.py`: use `platform.resolve_makemkv_binary()`, `platform.resolve_makemkv_disc_arg(job.devpath)`, and `update_makemkv_key(platform.makemkv_settings_path(), cfg.arm_config.get("MAKEMKV_PERMA_KEY", ""))`.

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_makemkv_macos.py test/unittest/test_makemkv_mainfeature.py test/unittest/test_ripper_makemkv_output_checker.py -v && flake8 arm/ripper/makemkv_key.py arm/ripper/makemkv.py arm/platform/macos.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/ripper/makemkv_key.py arm/ripper/makemkv.py arm/platform/macos.py test/unittest/test_makemkv_macos.py
git commit -m "feat(makemkv): add pure-Python key updater and macOS MakeMKV.app disc index mapping"
```

---

### Task 5: Apple VideoToolbox Detection & UHD 4K Preset Routing

**Files:**
- Modify: `arm/platform/macos.py`, `arm/ripper/handbrake.py`, `arm/ripper/ffmpeg.py`, `arm/ripper/arm_ripper.py`
- Test: `test/unittest/test_videotoolbox_presets.py`

**Interfaces:**
- Consumes: `arm/platform/` (`detect_hw_encoders`), `arm/config/config.py` (`HB_PRESET_UHD` optional key)
- Produces: `HwEncoderCapabilities` with `vt_h264`, `vt_h265`, `vt_h265_10bit`; UHD 4K preset selection falling back to `HB_PRESET_BD`; normalized `FFMPEG_CLI` lowercase process-name matching.

- [ ] **Step 1: Write the failing tests**

```python
def test_macos_detects_videotoolbox_encoders(monkeypatch):
    from arm.platform.macos import MacOSPlatform
    monkeypatch.setattr("subprocess.check_output", lambda cmd, **kw: b"vt_h264\nvt_h265\nvt_h265_10bit\nh264_videotoolbox\nhevc_videotoolbox\n")
    caps = MacOSPlatform().detect_hw_encoders("HandBrakeCLI", "ffmpeg")
    assert caps.vt_h264 and caps.vt_h265 and caps.vt_h265_10bit
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_videotoolbox_presets.py -v`
Expected: FAIL

- [ ] **Step 3: Implement VideoToolbox detection in `MacOSPlatform`, `HB_PRESET_UHD` routing in `handbrake.py`, and `FFMPEG_CLI` lowercase matching in `ffmpeg.py` / `utils.py`**

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_videotoolbox_presets.py test/unittest/test_handbrake_command.py -v && flake8 arm/platform/macos.py arm/ripper/handbrake.py arm/ripper/ffmpeg.py arm/ripper/arm_ripper.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/platform/macos.py arm/ripper/handbrake.py arm/ripper/ffmpeg.py arm/ripper/arm_ripper.py test/unittest/test_videotoolbox_presets.py
git commit -m "feat(transcode): add Apple VideoToolbox detection and optional HB_PRESET_UHD routing"
```

---

### Task 6: Apple Silicon Native Python Audio CD Ripper (`arm/ripper/audio_native.py`)

**Files:**
- Create: `arm/ripper/audio_native.py`
- Modify: `arm/ripper/main.py`, `arm/ripper/utils.py`
- Test: `test/unittest/test_audio_native.py`

**Interfaces:**
- Consumes: `arm/platform/` (`unmount_for_raw_access`), `arm/ripper/music_brainz.py`, `cd-paranoia`, `flac`/`lame`/`ffmpeg`, `mutagen`
- Produces:
  - `resolve_audio_ripper(platform_name: str, configured: str) -> str` (`"native"` on Darwin when `"auto"`, `"abcde"` on Linux when `"auto"`)
  - `rip_audio_native(job: Job, logfile: str | Path) -> bool`

- [ ] **Step 1: Write the failing tests**

```python
def test_resolve_audio_ripper_defaults():
    from arm.ripper.audio_native import resolve_audio_ripper
    assert resolve_audio_ripper("darwin", "auto") == "native"
    assert resolve_audio_ripper("linux", "auto") == "abcde"
    assert resolve_audio_ripper("darwin", "abcde") == "abcde"

def test_rip_audio_native_handles_missing_musicbrainz_metadata(tmp_path, monkeypatch):
    from arm.ripper.audio_native import sanitize_album_dir
    out = sanitize_album_dir(tmp_path, artist="", album="")
    assert out == tmp_path / "Unknown Artist" / "Unknown Album"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_audio_native.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `arm/ripper/audio_native.py` and wire into `main.py` / `utils.py`**
Run `platform.unmount_for_raw_access(job.devpath, force=True)`, rip WAVs via `cd-paranoia -B`, encode via `flac`/`lame`/`ffmpeg` according to `AUDIO_FORMAT`, tag + embed cover art via `mutagen`, and move to `<COMPLETED_PATH>/music/<Artist>/<Album>/`.

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_audio_native.py test/unittest/test_music_brainz_tracks.py test/unittest/test_music_brainz_cover.py -v && flake8 arm/ripper/audio_native.py arm/ripper/main.py arm/ripper/utils.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/ripper/audio_native.py arm/ripper/main.py arm/ripper/utils.py test/unittest/test_audio_native.py
git commit -m "feat(audio): add native arm64 Python Audio CD ripper using cd-paranoia and mutagen"
```

---

### Task 7: macOS Data / ISO Ripping (`dd` & `hdiutil`)

**Files:**
- Modify: `arm/ripper/utils.py` (`rip_data`)
- Test: `test/unittest/test_rip_data_macos.py`

**Interfaces:**
- Consumes: `arm/platform/` (`unmount_for_raw_access`), `DATA_RIP_METHOD` (`"dd"` | `"hdiutil"`)
- Produces: BSD-safe `dd` flags (filtering GNU `status=progress` on Darwin) and `hdiutil makehybrid` support.

- [ ] **Step 1: Write the failing test**

```python
def test_build_macos_dd_command_strips_gnu_status_progress():
    from arm.ripper.utils import build_data_dd_command
    cmd = build_data_dd_command("/dev/rdisk2", "/tmp/out.part", "conv=noerror,sync status=progress", is_macos=True)
    assert "status=progress" not in cmd
    assert "bs=2048" in cmd
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_rip_data_macos.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `build_data_dd_command` and update `rip_data()` for `unmount_for_raw_access` + `hdiutil` option**

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_rip_data_macos.py -v && flake8 arm/ripper/utils.py test/unittest/test_rip_data_macos.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/ripper/utils.py test/unittest/test_rip_data_macos.py
git commit -m "feat(data): support macOS unmountDisk, BSD-safe dd, and hdiutil ISO ripping"
```

---

### Task 8: Per-Drive File Locking & Structured Progress (`arm/core/locks.py`, `arm/core/progress.py`)

**Files:**
- Create: `arm/core/locks.py`, `arm/core/progress.py`
- Modify: `arm/ripper/main.py`, `arm/ripper/makemkv.py`, `arm/ripper/handbrake.py`, `arm/ripper/ffmpeg.py`, `arm/ripper/audio_native.py`, `arm/ui/json_api.py`
- Test: `test/unittest/test_locks_and_progress.py`

**Interfaces:**
- Produces:
  - `acquire_drive_lock(devpath: str, lock_dir: Path) -> ContextManager[bool]` (`fcntl.flock(..., LOCK_EX | LOCK_NB)`)
  - `JobProgressReporter(job_id: int, min_interval_sec: float = 1.5, callback: Callable[[dict], None] | None = None)` with `.update(stage: str, percent: float | None = None, eta: str | None = None, current_track: str | None = None, force: bool = False)`

- [ ] **Step 1: Write the failing tests**

```python
def test_drive_lock_blocks_concurrent_acquisition(tmp_path):
    from arm.core.locks import acquire_drive_lock, DriveLockedError
    with acquire_drive_lock("/dev/disk2", tmp_path):
        with pytest.raises(DriveLockedError):
            with acquire_drive_lock("/dev/disk2", tmp_path):
                pass
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_locks_and_progress.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `arm/core/locks.py`, `arm/core/progress.py`, and wire into rippers + `json_api.py` (DB-first progress with legacy log-scrape fallback)**

- [ ] **Step 4: Run full test suite + flake8**

Run: `pytest test/unittest -v && flake8 . --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/core/locks.py arm/core/progress.py arm/ripper arm/ui/json_api.py test/unittest/test_locks_and_progress.py
git commit -m "feat(core): add per-drive flock locking and structured SQLite WAL progress reporting"
```

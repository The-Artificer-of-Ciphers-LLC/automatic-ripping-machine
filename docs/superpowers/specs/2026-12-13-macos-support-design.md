# Native macOS Support Design Specification

**Feature:** Add Native macOS Support (CLI + `DiskArbitration` Watcher + Localhost Flask UI)  
**Target:** Automatic Ripping Machine (A.R.M. v2.25.0, forked from `upstream/main` at `81dd22b`)  
**Branch:** `feat/macos-support` (structured as 3 stackable, upstream-reviewable PR milestones)  
**Date:** 2026-12-13

---

## 1. Intent & Why

Today, A.R.M. only runs on macOS via an unsupported community workaround using QEMU-emulated Ubuntu inside UTM (`arm_wiki/Alternate-Install-macOS-UTM.md`), because Docker Desktop and Apple Virtualization cannot pass USB optical drives to Linux containers and A.R.M. hard-depends on Linux primitives (`pyudev`, `CDROM_DRIVE_STATUS` ioctl `0x5326`, `/dev/sr*`, `findmnt`/`mount`/`eject`, `udev` + `at`, and `/etc/arm/config`). That workaround forfeits Apple Silicon VideoToolbox hardware acceleration, requires manual USB re-attachment per plug-in, and suffers VirtFS permissions issues.

This specification defines how to add **first-class native macOS support** (Apple Silicon `arm64` and Intel `x86_64`) to A.R.M. on this fork with an explicit path to upstreaming via PRs. Release 1 delivers:
- A standalone, scriptable **`arm` CLI** and **`DiskArbitration` background watcher** (`LaunchAgent`),
- Native support for **all 4 currently supported disc types** (DVD, Blu-ray / UHD 4K, Audio CD, Data / ISO),
- Apple Silicon-optimized transcoding (**VideoToolbox**) and Audio CD ripping (**native `arm64` Python pipeline**),
- The existing **Flask Web UI running on `127.0.0.1`**, and
- Clean **core/service/event seams** so a post-release native macOS GUI (SwiftUI + `MenuBarExtra`) can attach with zero core rewrites.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
- **Zero Linux/Docker regression:** Preserve 100% of existing Linux bare-metal and Docker entrypoints (`arm/ripper/main.py -d sr0`, `arm/runui.py`, `setup/arm.yaml`, `scripts/docker/`, `udev` rules, `requirements.txt`).
- **Full media coverage on macOS:** Support DVD, Blu-ray / UHD 4K, Audio CD, and Data / ISO discs natively on Apple Silicon (`arm64`) and Intel (`x86_64`).
- **Apple Silicon optimization:** Use native `arm64` Homebrew binaries (`HandBrakeCLI`, `ffmpeg`, `libdvdcss`, `libdiscid`, `lsdvd`, `cd-paranoia`, `flac`, `lame`), `/Applications/MakeMKV.app/Contents/MacOS/makemkvcon`, Apple VideoToolbox presets (`vt_h264`, `vt_h265`, `vt_h265_10bit`, `h264_videotoolbox`, `hevc_videotoolbox`), and a native Python Audio CD pipeline on macOS.
- **First-class CLI & auto-ripping daemon:** Provide `arm` subcommands (`init`, `doctor`, `drives`, `rip`, `watch`, `web`, `jobs`, `logs`, `abandon`, `eject`, `config`, `service`) and automatic disc-insertion handling via macOS `DiskArbitration` + user `LaunchAgent`.
- **Working localhost Flask UI in Release 1:** `arm web` (and `arm/runui.py`) runs cleanly on `127.0.0.1` on macOS, surfacing VideoToolbox hardware status, macOS drives, manual rip triggers, eject, logs, and settings.
- **Post-release GUI readiness:** Expose a decoupled core service layer (`arm/core/service.py`) and SQLite WAL state in Release 1 so a future native SwiftUI `.app` (via a thin versioned local REST + SSE API on `arm.sock` added with the GUI) plugs in without rewriting the core.

### Non-Goals (Release 1)
- Building the native SwiftUI macOS GUI application (explicitly post-release).
- Mac App Store / App Sandbox distribution (structurally incompatible with `DiskArbitration` and `diskutil` Mach services).
- Migrating from SQLite to MySQL or PostgreSQL.
- Redesigning existing Flask HTML templates beyond macOS compatibility fixes (VideoToolbox badge, non-blocking manual rip trigger, safe CPU/temp display).
- Windows support.

### Anti-Goals
- Breaking upstream Linux/Docker CI or existing import contracts (`from arm.ui import db, app`).
- Running `HandBrakeCLI` or `ffmpeg` under Rosetta 2 on Apple Silicon (VideoToolbox session initialization can fail under Rosetta).
- Requiring `root` / a system `LaunchDaemon` for normal desktop ripping.
- Leaving Flask (`app`, `CSRFProtect`, `LoginManager`, UI blueprints) coupled to the ripper or CLI import path.

---

## 3. Global Constraints

- **Python version floor & ceiling:** `3.9` through `3.12` (matching `.github/workflows/main.yml`). Every module must use `from __future__ import annotations`; do not use Python 3.10+ `match/case` or 3.11+ stdlib-only `tomllib` without fallback.
- **Linting:** All Python files must pass `flake8 . --max-complexity=15 --max-line-length=120 --show-source --statistics`.
- **Packaging compatibility:** Keep `requirements.txt` (`-r arm-dependencies/requirements.txt`) intact for Linux/Docker CI; add `pyproject.toml` defining core dependencies, optional extras (`[macos]`, `[linux]`, `[web]`, `[dev]`), and the `arm` console script.
- **macOS execution context:** Unsandboxed user-space CLI or user **`LaunchAgent`** (`~/Library/LaunchAgents/com.arm.agent.plist`) running in the logged-in user's Aqua session so `/dev/rdiskN` console ownership, `~/Library/MakeMKV/settings.conf`, and macOS TCC permissions align.
- **Schema compatibility:** All database changes must be forward Alembic migrations from current head `edf2272c0a9d` with no destructive column drops.

### Upstream PR, Versioning & Wiki Compliance
- **Wiki workflow (`arm_wiki/Contribute-Wiki.md`):** All user-facing documentation changes MUST live in `arm_wiki/` inside the same PR (upstream syncs `arm_wiki/` to the GitHub Wiki upon merge), and every new wiki page MUST be registered in `arm_wiki/_Sidebar.md` following existing naming conventions.
- **`README.md` update (`arm_wiki/Contribute.md`):** Update `README.md` to reflect native macOS support alongside Linux/Docker.
- **PR sizing & titles (`arm_wiki/Contribute.md`):** Keep PRs focused and reviewable (the 3-PR milestone stack). Prefix upstream PR titles with `[BUGFIX]` (for shared bug-fix PRs) or `[FEATURE]` (for backwards-compatible feature PRs) so upstream GitHub Actions auto-manages Semantic Versioning in `VERSION`. **Do NOT manually edit `VERSION` in PR commits.**
- **PEP8 / `flake8`:** All new and modified Python files must pass `flake8 . --max-complexity=15 --max-line-length=120` (and `pycodestyle` compliance).
- **Fork-local planning docs:** `docs/superpowers/` specs and plans are fork-local working documents and MUST be excluded/omitted from upstream PRs (only `arm_wiki/` and `README.md` carry upstream documentation).

---

## 4. Approaches Considered & Selected Approach

1. **Approach 1 — Minimal Platform Shim (Surgical OS Branching in Place):** Keep `arm/ui/__init__.py` owning Flask + `db` and patch `pyudev`/`ioctl`/`mount`/`eject` inline. *Rejected:* Leaves CLI/ripper coupled to Flask's import-time cascade (`arm/ui/__init__.py` boots all 8 blueprints and `arm_db_cfg()`), keeps progress tied to `json_api.py` log scraping, and forces a rewrite for any post-release GUI.
2. **Approach 2 — Layered Core + Platform Extraction with Backwards-Compatible Shims *(Selected)*:** Extract standalone DB, lazy OS-aware config, core services, and an `arm/platform/` abstraction (`LinuxPlatform` + `MacOSPlatform`) while preserving `from arm.ui import db, app` and all Linux entrypoints as thin compatibility shims. *Selected because* it aligns directly with upstream A.R.M.'s v3.x roadmap (`arm_wiki/Status-Roadmap.md`), splits cleanly into 3 stackable upstream PRs, optimizes Apple Silicon, supports localhost Flask UI in Release 1, and prepares clean seams for a post-release native GUI.
3. **Approach 3 — Sidecar macOS Supervisor Around Unmodified Ripper:** Build an external macOS supervisor writing directly to `arm.db`. *Rejected:* Duplicates A.R.M.'s identification, track selection, naming, and transcoding logic and is not upstreamable.

---

## 5. Architecture & Milestone Specifications

Work is organized into **3 stackable PR milestones**. Each milestone compiles, passes linting, and passes the test suite independently on both Linux and macOS.

### Milestone 1 (PR 1): Cross-Platform Core, Config, DB & Test Foundation
*Zero Linux behavior change; makes `arm` importable and testable on macOS without Flask or `pyudev`.*

#### 5.1.1 Standalone Database & Alembic Layer (`arm/db.py`)
- Create `arm/db.py` owning SQLAlchemy `Base` (`sqlalchemy.orm.declarative_base()`, compatible with both SQLAlchemy 1.4 and 2.0 on Python 3.9–3.12), lazy `init_db(db_url: str)`, `get_engine()`, `get_session()` (`scoped_session`), and `session_scope()`.
- Attach a SQLite `connect` event listener enabling:
  - `PRAGMA journal_mode=WAL;`
  - `PRAGMA busy_timeout=5000;`
  - `PRAGMA foreign_keys=ON;`
- Provide Flask-free Alembic helpers (`run_migrations(db_url, migrations_dir)`, `get_db_revision(db_url)`, `get_head_revision(migrations_dir)`) using `alembic.config.Config` and `alembic.command.upgrade`.
- Update `arm/migrations/env.py` to use `config.get_main_option("sqlalchemy.url")` when invoked standalone, falling back to Flask `current_app` only when run via `Flask-Migrate`, and enable `render_as_batch=True` for SQLite.
- Add a forward Alembic migration from `edf2272c0a9d` using `with op.batch_alter_table(...)` on `job`, `system_drives`, and `system_info`:
  - Widen `job.devpath` (`String(15)` → `String(64)` for `/dev/rdiskNN`), `job.mountpoint` (`String(20)` → `String(255)` for `/Volumes/<Title>`), `system_drives.connection` (`String(5)` → `String(32)` for `Thunderbolt`/`USB` strings), and `system_info.cpu` (`String(20)` → `String(100)` for Apple Silicon/Intel brand strings).
  - Add nullable structured progress columns on `job` alongside existing `stage` (`String(63)`): `progress_percent` (`Float`, nullable), `eta` (`String(64)`, nullable), and `current_track` (`String(64)`, nullable).

#### 5.1.2 Decoupled Models (`arm/models/`)
- Update all 9 models (`Job`, `Track`, `Config`, `SystemDrives`, `SystemInfo`, `UISettings`, `Notifications`, `User`, `AlembicVersion`) to inherit from `arm.db.Base` (with a `query` descriptor/property backed by `get_session().query_property()` so existing `Model.query...` callers continue working unchanged).
- `arm/models/user.py`: Replace hard top-level `from flask_login import UserMixin` with an optional import + minimal pure-Python fallback mixin (`is_authenticated`, `is_active`, `is_anonymous`, `get_id`).
- `arm/models/job.py`:
  - Remove top-level `import pyudev`; delegate `parse_udev()` / disc probing to `arm.platform`.
  - Add `Job.__init__(self, devpath: Optional[str] = None)` support so imported/deviceless jobs (e.g., `import_movie_add`) do not hardcode `"/dev/sr0"`.
  - Replace cross-process `hash(psutil.Process(pid))` in `Job.get_pid()` and `clean_old_jobs()` with `pid_create_time` / `psutil.Process(pid).create_time()` comparison (stored in `pid_hash` as integer epoch seconds or validated via `pid_exists` + command/create_time) to eliminate `PYTHONHASHSEED` randomization bugs.
- `arm/models/system_drives.py`: Remove top-level `import fcntl`, Linux `ioctl(0x5326)` in `_tray_status()`, and Linux `eject` subprocess calls in `SystemDrives.eject()`; delegate both to `arm.platform.get_platform()`. Keep `CDS` enum in `arm/models/system_drives.py` (or re-export from `arm/platform/base.py`).
- `arm/models/system_info.py`: Fix Darwin `sysctl` branch (`L37`) to `.decode("utf-8").strip()`.

#### 5.1.3 Lazy, OS-Aware Configuration (`arm/config/`)
- Move `arm/ui/comments.json` → `arm/config/comments.json` (retain a fallback path check in `arm/ui/comments.json` if needed).
- Refactor `arm/config/config.py`:
  - Provide explicit `load_config(config_path: Optional[Path] = None) -> ArmConfigBundle` and `get_config()` / `reload_config()`.
  - Remove import-time in-place rewriting of `arm.yaml`; only merge/write `arm.yaml` during explicit `arm init` or UI/CLI settings persistence.
  - Make `ABCDE_CONFIG_FILE` optional at load time (return `""` if missing rather than raising `FileNotFoundError`), and only require it when `abcde` is actually invoked.
  - Maintain backwards-compatible module-level `arm_config`, `apprise_config`, `abcde_config`, `arm_config_path` accessors backed by lazy loading when `ARM_CONFIG_FILE` or default OS path exists.
- OS-default path resolution:
  - **Linux:** Preserve `/etc/arm/config/arm.yaml`, `/etc/arm/config/apprise.yaml`, `/etc/arm/config/abcde.conf`, `/home/arm/...`, `/opt/arm/`.
  - **macOS (`platformdirs`):**
    - Config & DB dir: `~/Library/Application Support/ARM/` (`arm.yaml`, `apprise.yaml`, `arm.db`)
    - Logs dir: `~/Library/Logs/ARM/`
    - Runtime/locks dir: `~/Library/Application Support/ARM/run/`
    - Default media dirs: `~/Movies/ARM/{raw,transcode,completed}/` and `~/Music/ARM/`
    - `ARM_CONFIG_FILE` environment variable overrides default lookup on all platforms.

#### 5.1.4 Core Extractions (`arm/core/`)
- Move `arm/ui/metadata.py` → `arm/core/metadata.py` (replace `app.logger` with `logging.getLogger(__name__)`); keep a thin re-export in `arm/ui/metadata.py`.
- Move `arm/ui/constants.py` → `arm/core/constants.py`; keep a thin re-export in `arm/ui/constants.py`.
- Extract shared core helpers (`database_updater`, `job_dupe_check`, `clean_for_filename`, `terminate_process`) into `arm/core/utils.py` to remove duplication between `arm/ripper/utils.py` and `arm/ui/utils.py`.
- Replace `netifaces` in `arm/runui.py` and `arm/ripper/utils.py` with a pure-stdlib `get_local_ip()` helper using `socket`.

#### 5.1.5 Lazy Flask UI Factory (`arm/ui/`)
- Refactor `arm/ui/__init__.py` to expose `create_app(config_path: Optional[Path] = None) -> Flask` with **zero work at import time**: remove module-level `app.app_context().push()`, `arm_db_cfg()`, and `DriveUtils.drives_update()`.
- Provide lazy compatibility wrappers (`app`, `db`) for `arm/runui.py` and existing tests until callers migrate to `create_app()`.
- Consolidate the three duplicate `LoginManager` initializations (`arm/ui/__init__.py`, `arm/ui/auth/auth.py`, `arm/ui/routes.py`) into `create_app()`.
- Fix `ServerUtil.get_cpu_temp()` (`arm/ui/settings/ServerUtil.py:46`) with `if not hasattr(psutil, "sensors_temperatures"): return ...`, fix `arm/ui/utils.py:761` Darwin `.decode()`, and change `fix_permissions` fallback `uid`/`gid` (`arm/ui/utils.py:574-586`) to `os.getuid()` / `os.getgid()`.

#### 5.1.6 Packaging & Test Harness
- Add `pyproject.toml`:
  - Core deps: `PyYAML`, `requests`, `urllib3`, `xmltodict`, `apprise`, `musicbrainzngs`, `pydvdid`, `prettytable`, `psutil`, `SQLAlchemy`, `alembic`, `discid`, `platformdirs`, `click`, `rich`, `mutagen`.
  - Extras:
    - `macos = ["pyobjc-framework-DiskArbitration>=10.0"]`
    - `linux = ["pyudev>=0.24"]`
    - `web = ["Flask", "Flask-SQLAlchemy", "Flask-Migrate", "Flask-WTF", "WTForms", "Flask-Login", "Flask-Cors", "Werkzeug", "bcrypt", "waitress"]`
    - `dev = ["pytest", "flake8"]`
  - Entry point: `[project.scripts] arm = "arm.cli.main:cli"`.
- Add `test/conftest.py` providing isolated `tmp_path` SQLite DB, config, and log directories; remove hardcoded `/opt/arm` `sys.path` mutations from `test/unittest/`.
- Update `.github/workflows/main.yml` to run `pytest` on both `ubuntu-24.04` (Python 3.9–3.12) and `macos-14` (Apple Silicon, Python 3.9–3.12) alongside the existing `flake8` lint and Ubuntu `runui.py` smoke test.

---

### Milestone 2 (PR 2): Platform Abstraction (`arm/platform/`) & Full macOS Media Support
*Isolates every OS primitive behind `PlatformBackend` and implements native macOS ripping/transcoding for all 4 disc types.*

#### 5.2.1 Platform Contract (`arm/platform/base.py`)
Define `PlatformBackend` (`typing.Protocol`) and dataclasses:
- `OpticalDriveInfo`: `devpath`, `raw_devpath`, `mountpoint`, `maker`, `model`, `serial`, `connection`, `read_cd`, `read_dvd`, `read_bd`, `firmware`, `location`, `mdisc`
- `DiscInfo`: `devpath`, `raw_devpath`, `mountpoint`, `label`, `disctype` (`dvd|bluray|music|data|unknown`), `fs_type`, `media_type`
- `HwEncoderCapabilities`: `nvenc`, `qsv`, `vcn`, `vt_h264`, `vt_h265`, `vt_h265_10bit`
- `DiscEvent`: `event_type` (`inserted|ejected|changed`), `devpath`, `raw_devpath`, `mountpoint`, `volume_name`

Required `PlatformBackend` methods:
- `list_optical_drives() -> list[OpticalDriveInfo]`
- `get_tray_status(devpath: str) -> CDS`
- `probe_disc(devpath: str) -> DiscInfo`
- `ensure_mounted(devpath: str) -> Optional[Path]`
- `unmount_for_raw_access(devpath: str, force: bool = False) -> None`
- `eject(devpath: str, mode: str = "eject") -> bool` (`"eject" | "close" | "toggle"`)
- `resolve_makemkv_binary() -> Optional[Path]`
- `resolve_makemkv_disc_arg(devpath: str) -> str`
- `makemkv_settings_path() -> Path`
- `detect_hw_encoders(handbrake_cli: str, ffmpeg_cli: str) -> HwEncoderCapabilities`
- `inhibit_sleep(reason: str) -> ContextManager[None]`
- `syslog_address() -> Optional[str]`
- `watch_drives(stop_event: threading.Event) -> Iterator[DiscEvent]`

Factory: `get_platform() -> PlatformBackend` (`sys.platform == "darwin"` → `MacOSPlatform`, `"linux"` → `LinuxPlatform`).

#### 5.2.2 `LinuxPlatform` (`arm/platform/linux.py`)
Wraps existing Linux behavior verbatim (`pyudev` enumeration/probing, `ioctl(0x5326)` tray check, `findmnt --json` / `mount --source` / `umount`, `eject --verbose --cdrom --scsi`, `/dev/log`, `shutil.which("makemkvcon")`, `~/.MakeMKV/settings.conf`, QSV/NVENC/VCN detection, no-op sleep inhibitor).

#### 5.2.3 `MacOSPlatform` (`arm/platform/macos.py`)
- **Drive enumeration:** Combine `ioreg -r -c IOBDBlockStorageDevice -a` (plus `IODVDBlockStorageDevice`, `IOCDBlockStorageDevice`) parsed via `plistlib` for stable Vendor/Product/Serial/USB Location ID, and `diskutil list -plist` + `diskutil info -plist /dev/diskN` for live BSD device node, `OpticalMediaType`, `FilesystemType`, `VolumeName`, and `MountPoint`.
- **Device normalization:** Accept `diskN`, `/dev/diskN`, `/dev/rdiskN`, or `/Volumes/<Name>`; normalize cleanly between block `/dev/diskN` (for `diskutil`) and raw `/dev/rdiskN` (for `dd`, `libdiscid`, `cd-paranoia`, MakeMKV DRV matching).
- **Mount / Unmount / Eject:**
  - Read macOS auto-mounted `/Volumes/<Name>` (or `diskutil mountDisk /dev/diskN` if unmounted) for `VIDEO_TS`, `BDMV`, `JACKET_P` inspection.
  - Before raw device access (`dd`, `cd-paranoia`, `cd-discid`), call `diskutil unmountDisk [force] /dev/diskN` (drops filesystem lock without opening the tray).
  - Eject / tray control via `diskutil eject /dev/diskN` and `drutil tray open|close|eject`.
- **MakeMKV:**
  - Locate `/Applications/MakeMKV.app/Contents/MacOS/makemkvcon` (fallback `shutil.which("makemkvcon")`).
  - Map `/dev/rdiskN` → `disc:<index>` via `makemkvcon -r --cache=1 info disc:9999` (`DRV:` lines) with `makemkvcon f --list` fallback.
  - Target `~/Library/MakeMKV/settings.conf`.
  - Replace `scripts/update_key.sh` (GNU `grep -oP`, `sed -i`, hardcoded `/home/arm`) with pure-Python `arm/ripper/makemkv_key.py` targeting `platform.makemkv_settings_path()` on both macOS and Linux (keeping `update_key.sh` untouched for any external caller).
- **Video Transcoding (DVD, Blu-ray, UHD 4K):**
  - Detect `vt_h264`, `vt_h265`, `vt_h265_10bit` in `HandBrakeCLI` and `h264_videotoolbox`, `hevc_videotoolbox` in `ffmpeg`.
  - Support optional `HB_PRESET_UHD` config key (used for 4K UHD Blu-ray when `HB_PRESET_UHD` is set, falling back to `HB_PRESET_BD`), while keeping Linux `setup/arm.yaml` defaults untouched.
  - `arm init` on macOS writes VideoToolbox-ready defaults (`HB_PRESET_DVD: "H.265 Apple VideoToolbox 1080p60"`, `HB_PRESET_BD: "H.265 Apple VideoToolbox 1080p60"`, `HB_PRESET_UHD: "H.265 Apple VideoToolbox 2160p60 4K"`, `FFMPEG_CLI: "ffmpeg"`, `FFMPEG_LOCAL: "ffmpeg"`).
- **Audio CD Ripping (`arm/ripper/audio_native.py`):**
  - Add config keys `AUDIO_RIPPER: "auto"` (`"auto" | "native" | "abcde"`) and `AUDIO_FORMAT: "flac"` (`"flac" | "mp3" | "alac" | "aac"`). On Linux `"auto"` resolves to `"abcde"` (100% preserved); on macOS `"auto"` resolves to `"native"`.
  - Native pipeline: `unmount_for_raw_access(devpath, force=True)` → `discid.read(raw_devpath)` + existing `music_brainz.py` (album/track metadata + Cover Art Archive art) → `cd-paranoia -B` (Homebrew `libcdio-paranoia`, native `arm64`) into `RAW_PATH` → encode via `flac` / `lame` / `ffmpeg` → tag & embed cover art via `mutagen` → move to `<COMPLETED_PATH>/music/<Artist>/<Album>/` → update `Track` rows & progress.
  - `abcde` remains selectable via `AUDIO_RIPPER: "abcde"` for users who supply a macOS `abcde.conf`.
- **Data / ISO Ripping:**
  - Add optional config key `DATA_RIP_METHOD: "dd"` (`"dd" | "hdiutil"`).
  - On macOS: `unmount_for_raw_access(devpath)` → `dd if=/dev/rdiskN of=<raw>/<label>.part bs=2048` (filtering/ignoring GNU-only `status=progress` if present in `DATA_RIP_PARAMETERS`), or `hdiutil makehybrid -iso -joliet -udf -o <out>.iso <mountpoint>` when `DATA_RIP_METHOD: "hdiutil"`.
- **Sleep Prevention & Logging:**
  - `inhibit_sleep` runs `caffeinate -is -w <os.getpid()>` during active rip/transcode stages.
  - macOS defaults `--syslog=False` (`syslog_address()` returns `"/var/run/syslog"` only when `--syslog` is explicitly passed).

#### 5.2.4 Per-Drive Locking & Structured Progress (`arm/core/progress.py`)
- Acquire a non-blocking advisory per-drive file lock (`fcntl.flock` on `<runtime_dir>/locks/<drive_slug>.lock`) before creating a `Job`, closing the duplicate-trigger race window in `arm/ripper/main.py:211-221`.
- Add `JobProgressReporter` (`arm/core/progress.py`) used by `makemkv.py`, `handbrake.py`, `ffmpeg.py`, `audio_native.py`, and `utils.rip_data()` to persist `stage`, `progress_percent`, `eta`, and `current_track` to SQLite (WAL mode, throttled every ~1–2s) and emit in-process callbacks for foreground CLI (`arm rip`) Rich progress bars. `json_api.py` reads DB progress first and falls back to legacy log scraping only when DB progress is `None`. *(Engineer call: cross-process progress between `arm.ripper.main` worker processes, `arm web`, and future SSE subscribers uses SQLite WAL as the single source of truth rather than child-to-parent socket IPC, so jobs started manually via `arm rip` or the Web UI are observed identically.)*

---

### Milestone 3 (PR 3): Native macOS CLI, `DiskArbitration` Watcher, Localhost Flask UI & Packaging

#### 5.3.1 Unified Service Layer (`arm/core/service.py`)
Expose a single Python façade backing both CLI and Flask UI:
- `scan_drives()`, `list_drives()`
- `start_rip(devpath, mode=None, skip_transcode=None, eject=None, background=True)` (spawns `sys.executable -m arm.ripper.main -d <devpath>` cleanly without shell wrappers)
- `list_jobs(status=None, limit=50)`, `get_job(job_id)`, `select_tracks(job_id, track_ids)`, `update_job_title(job_id, title, year, video_type, imdb_id)`
- `abandon_job(job_id)` (terminates process tree via `psutil`, marks `fail`, releases lock, ejects if configured)
- `eject_drive(drive_id_or_devpath, mode="eject")`
- `read_log_chunk(logfile, offset=0, file_id=None, mode="full")` (reusing the bounded `1 MiB` + `X-Log-Id` cursor protocol from `arm/ui/logs/logs.py`)
- `get_config()`, `update_config(patch)`, `run_doctor()`

#### 5.3.2 `arm` CLI (`arm/cli/`)
Implemented with `click` + `rich`, supporting `--json` on all query/control commands:
- `arm init [--media-dir PATH] [--non-interactive]` — creates macOS config/log/media dirs, writes VideoToolbox-tuned `arm.yaml` & `apprise.yaml`, initializes SQLite DB & Alembic migrations, scans attached optical drives.
- `arm doctor [--json]` — checks `MakeMKV.app` (`makemkvcon`, key/beta-key, `com.apple.quarantine` xattr), `HandBrakeCLI`, `ffmpeg`, `ffprobe`, `libdvdcss`, `libdiscid`, `lsdvd`, `cd-paranoia`, `flac`, Apple Silicon native `arm64` binary slices + VideoToolbox support, TCC Removable Volumes read access, and `com.apple.digihub` CDs/DVDs auto-open settings.
- `arm drives [--scan] [--json]` — lists drives, BSD device nodes, media state, and active jobs.
- `arm rip [DRIVE] [--mode auto|manual|backup|mkv] [--skip-transcode] [--no-eject] [--json]` — foreground rip with Rich live progress; interactive track selection prompt when `--mode manual`; clean `SIGINT`/`SIGTERM` teardown.
- `arm watch [--poll]` — watches drive/disc events via `DiskArbitration` (`pyobjc-framework-DiskArbitration` on `CFRunLoop`: `DADiskRegisterAppearedCallback`, `DADiskRegisterDescriptionChangedCallback`, `DADiskRegisterDisappearedCallback`) with a `diskutil`/`ioreg` polling fallback (`--poll`). Spawns ripper workers respecting `MAX_CONCURRENT_*` and per-drive locks. *(Engineer call: defer the `--api-socket` Unix-socket REST+SSE server to the post-release GUI phase to keep PR 3 focused and upstream-reviewable; Release 1 provides the underlying `arm/core/service.py` and SQLite WAL state.)*
- `arm web [--host 127.0.0.1] [--port 8080] [--open]` — runs the Flask Web UI on localhost via Waitress.
- `arm jobs [--active|--failed|--success|--all] [--limit N] [--json]`
- `arm logs <job_id_or_file> [--follow] [--arm-only]`
- `arm abandon <job_id>` / `arm eject [DRIVE] [--close|--toggle]` / `arm config path|get|set|edit`
- `arm service install|uninstall|status [--with-web]` — writes `~/Library/LaunchAgents/com.arm.agent.plist` (injecting `/opt/homebrew/bin:/usr/local/bin` into `PATH`, `RunAtLoad`, `KeepAlive`, logs in `~/Library/Logs/ARM/`) and manages it via `launchctl bootstrap gui/<uid>` / `launchctl bootout`.

#### 5.3.3 Localhost Flask UI macOS Compatibility (`arm/ui/`)
- Default `WEBSERVER_IP` on macOS to `"127.0.0.1"` (Linux keeps `"x.x.x.x"` auto-detect).
- Update `GET /drive/manual/<id>` (`arm/ui/settings/settings.py:389-426`) to call `service.start_rip(..., background=True)` instead of blocking on `scripts/docker/docker_arm_wrapper.sh`.
- Fix `restart_ui()` (`arm/ui/json_api.py:608-617`) to never execute `pkill python3`.
- Update `import_movie_add` (`arm/ui/utils.py:872`) to use `Job()` without hardcoded `"/dev/sr0"`.
- Update `check_hw_transcode_support()` (`arm/ui/settings/settings.py:147-175`) and `sysinfo.html` to detect and display Apple VideoToolbox alongside NVENC, QSV, and VCN.

#### 5.3.4 Packaging, Upstream Wiki & Documentation
- Add `Brewfile` at repo root (`handbrake`, `ffmpeg`, `libdvdcss`, `libdiscid`, `lsdvd`, `libcdio-paranoia`, `flac`, `lame`, optional `openjdk`, `cask "makemkv"`).
- Adhere to `arm_wiki/Contribute-Wiki.md` and `arm_wiki/Contribute.md`:
  - Create `arm_wiki/Alternate-Install-macOS.md` (matching `Alternate-Install-Ubuntu.md`, `Alternate-Install-Debian.md`, `Alternate-Install-macOS-UTM.md`) covering Homebrew setup, `arm init`, `arm doctor`, TCC Full Disk Access for `LaunchAgent`, MakeMKV Gatekeeper first-run, and disabling macOS auto-launch of Music/DVD Player.
  - Create `arm_wiki/Hardware-Transcode-Apple-VideoToolbox.md` (matching `Hardware-Transcode-Intel-QSV.md`, `Hardware-Transcode-AMD-VCE.md`, `Hardware-Transcode-Nvidia-NVENC.md`) documenting HandBrakeCLI `vt_h264`/`vt_h265`/`vt_h265_10bit` and FFmpeg `*_videotoolbox` presets on Apple Silicon and Intel Macs.
  - Update `arm_wiki/_Sidebar.md`: register `[macOS (Native)](Alternate-Install-macOS)` under **Alternate Installations** (above `[macOS with UTM (Docker)](Alternate-Install-macOS-UTM)`) and `[Apple VideoToolbox support](Hardware-Transcode-Apple-VideoToolbox)` under **Hardware Configuration**.
  - Update `arm_wiki/Config-arm.yaml.md` (document new optional keys: `HB_PRESET_UHD`, `AUDIO_RIPPER`, `AUDIO_FORMAT`, `DATA_RIP_METHOD`), `arm_wiki/MakeMKV-Info.md` (document macOS `~/Library/MakeMKV/settings.conf` and `/Applications/MakeMKV.app/Contents/MacOS/makemkvcon`), `arm_wiki/Web-Settings-System-Info.md` (Apple VideoToolbox indicator), `arm_wiki/Alternate-Install-macOS-UTM.md` (add top note pointing users to native `Alternate-Install-macOS.md`), and `README.md`.
- **Upstream PR titles for the 3-PR stack** (without manually editing `VERSION`):
  - PR 1: `[FEATURE] Decouple ARM core DB/config/metadata and add cross-platform pytest CI`
  - PR 2: `[FEATURE] Add platform abstraction layer and native macOS media ripping backend`
  - PR 3: `[FEATURE] Add macOS CLI, DiskArbitration watcher, localhost UI support, and macOS wiki docs`

---

### Milestone 4: Fork QA, Hardware Verification & Upstream PR Submission Workflow
*Establishes the repeatable fork-first QA, real-hardware optical disc verification, upstream rebase/sync, and clean stacked-PR submission process into `automatic-ripping-machine/automatic-ripping-machine`.*

#### 5.4.1 Fork vs. Upstream Branch Topology
- `main` (`origin/main`) strictly mirrors `upstream/main` fast-forward only (`git fetch upstream && git merge --ff-only upstream/main`).
- `feat/macos-support` is the long-lived fork integration & QA branch holding Milestones 1–3 plus fork-local planning artifacts (`docs/superpowers/`).
- Clean upstream submission branches are cut from `upstream/main`:
  - `pr/1-core-db-config-foundation`
  - `pr/2-platform-macos-backend`
  - `pr/3-macos-cli-watcher-ui-docs`
  Each PR branch strictly excludes `docs/superpowers/` and leaves `VERSION` untouched.

#### 5.4.2 Fork QA Gates (Required Before Any Upstream PR)
1. **Automated Fork CI Matrix:** Run GitHub Actions on `origin` across `ubuntu-24.04` (Python 3.9–3.12: `flake8`, `pytest`, `runui.py` smoke test, Docker image build check) and `macos-14` Apple Silicon (Python 3.9–3.12: `flake8`, `pytest`, `arm init`, `arm doctor --json`, `arm web` localhost smoke test).
2. **Real-Hardware Optical Disc QA Matrix (macOS Apple Silicon + Intel):** End-to-end verification on physical discs: DVD (standard + Track-99), Blu-ray 1080p, UHD 4K Blu-ray, Audio CD (`libdiscid` + MusicBrainz + native `cd-paranoia` + `mutagen`), Data/ISO (`dd` and `hdiutil`), `arm watch` + `LaunchAgent` (TCC + `caffeinate` + duplicate-trigger lock), and localhost Flask UI (`arm web` on `127.0.0.1`).
3. **Linux / Docker Regression Gate:** Build and smoke-test the existing Linux `Dockerfile` and `udev` wrapper compatibility against `upstream/main`.
4. **Upstream PR Hygiene Gate (`Contribute.md` & `Contribute-Wiki.md`):** Automated script (`docs/superpowers/scripts/check_pr_hygiene.sh`, fork-local) verifying zero `docs/superpowers/` paths in the PR diff, `VERSION` unmodified, `flake8` clean, all new `arm_wiki/*.md` pages linked in `arm_wiki/_Sidebar.md`, `README.md` updated (for PR 3), and PR titles prefixed `[FEATURE]` / `[BUGFIX]`.

#### 5.4.3 Long-Term Fork Sync & Stacked PR Progression
1. Keep `feat/macos-support` synced with `upstream/main` via rebase/merge as upstream advances (resolving any Alembic head conflicts before cutting PR branches).
2. Extract and submit PR 1 (`pr/1-core-db-config-foundation` → `upstream/main`).
3. Once PR 1 merges, fast-forward `main` to `upstream/main`, rebase PR 2 onto `main`, run hygiene + CI gates, and submit PR 2.
4. Once PR 2 merges, repeat for PR 3.

---

### Post-Release: Optional Native macOS Graphical Front End
- **Recommended Flagship GUI:** Unsandboxed native **SwiftUI + `MenuBarExtra` `.app`** (Developer ID signed & notarized, distributed via Homebrew Cask / DMG) — or a thin `WKWebView` shell over `arm web`.
- **Local Daemon API Contract (added post-release alongside the GUI, wrapping `arm/core/service.py`):**
  - Unix domain socket `~/Library/Application Support/ARM/arm.sock` (mode `0600`, zero network exposure, zero auth friction for same-user GUI) serving versioned JSON REST (`/api/v1/health`, `/api/v1/drives`, `/api/v1/drives/{id}/rip`, `/api/v1/drives/{id}/eject`, `/api/v1/jobs`, `/api/v1/jobs/{id}/tracks`, `/api/v1/jobs/{id}/logs`, `/api/v1/jobs/{id}/abandon`, `/api/v1/config`) plus **SSE event stream** (`/api/v1/events`) emitting `drive_attached`, `disc_inserted`, `job_started`, `job_identified`, `job_progress`, `job_waiting_manual`, `job_completed`, `job_failed`, `disc_ejected` (combining in-process `DiskArbitration` events with SQLite WAL job/progress polling while subscribers are connected).
  - Guarantees zero core rewrites regardless of whether the post-release GUI is SwiftUI, `WKWebView`, or Tauri.

---

## 6. What's Left to the Builder

- Internal helper decomposition within each new module (`arm/platform/macos.py`, `arm/cli/`, `arm/ripper/audio_native.py`).
- Exact Rich terminal table styling, progress bar layout, and Click help text.
- Specific unit-test mock factories and sample plist/MakeMKV/HandBrake fixture payloads in `test/`.

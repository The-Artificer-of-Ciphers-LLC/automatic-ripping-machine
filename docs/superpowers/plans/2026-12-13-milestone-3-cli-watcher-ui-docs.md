# Milestone 3: Native macOS CLI, `DiskArbitration` Watcher, Localhost UI & Docs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the `arm` CLI, `DiskArbitration` background watcher + `LaunchAgent` installer, working localhost Flask Web UI on macOS, `Brewfile`, and upstream-compliant `arm_wiki/` + `README.md` documentation.

**Architecture:** Build `ArmService` (`arm/core/service.py`) as the single programmatic façade over `arm/db.py`, `arm/config/`, `arm/platform/`, and `arm/ripper/`. Both the Click+Rich CLI (`arm/cli/`) and the Flask UI (`arm/ui/`) consume `ArmService`, eliminating shell-wrapper hacks and `pkill python3`.

**Tech Stack:** Python 3.9–3.12, `click`, `rich`, `pyobjc-framework-DiskArbitration` (with `diskutil`/`ioreg` polling fallback), `launchd`, Waitress/Flask, Homebrew `Brewfile`.

**Spec:** [2026-12-13-macos-support-design.md](file:///Users/trekkie/projects/automatic-ripping-machine/docs/superpowers/specs/2026-12-13-macos-support-design.md)

## Global Constraints

- Python `3.9`–`3.12` (`from __future__ import annotations`); `flake8 . --max-complexity=15 --max-line-length=120`.
- Follow `arm_wiki/Contribute-Wiki.md` and `arm_wiki/Contribute.md`: all user docs live in `arm_wiki/`, every new wiki page is registered in `arm_wiki/_Sidebar.md`, `README.md` is updated, and `VERSION` is NOT manually edited.
- Defer the Unix-socket REST+SSE server (`arm.sock`) to the post-release GUI phase; Release 1 provides `ArmService` and SQLite WAL state.
- On macOS, default `WEBSERVER_IP` to `"127.0.0.1"` for localhost-only security.

## Review Focus

- `DiskArbitration` firing `DADiskAppearedCallback` before `DAVolumePath` is populated: watcher must also handle `DADiskDescriptionChangedCallback` and debounce per-device events (pinned in Task 4).
- `arm doctor` detecting an `x86_64` (Rosetta 2) `HandBrakeCLI` or `ffmpeg` binary on an `arm64` Apple Silicon host via `file` / Mach-O header check and warning clearly (pinned in Task 2).
- `arm rip` receiving `SIGINT` or `SIGTERM` mid-rip must mark the `Job` as `fail`, release the per-drive `flock`, and respect `AUTO_EJECT` (pinned in Task 3).
- `arm service install` must inject `/opt/homebrew/bin:/usr/local/bin` into the `LaunchAgent` plist `EnvironmentVariables.PATH` so GUI/background `launchd` finds Homebrew tools (pinned in Task 4).
- `GET /drive/manual/<id>` in Flask UI must spawn `service.start_rip(..., background=True)` non-blockingly without `scripts/docker/docker_arm_wrapper.sh` (pinned in Task 5).

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `arm/core/service.py` | Create | `ArmService` façade (`scan_drives`, `list_drives`, `start_rip`, `list_jobs`, `get_job`, `select_tracks`, `update_job_title`, `abandon_job`, `eject_drive`, `read_log_chunk`, `get_config`, `update_config`, `run_doctor`) |
| `arm/cli/__init__.py`, `arm/cli/main.py` | Create | Root Click group (`arm`) and command registration |
| `arm/cli/commands_setup.py`, `arm/cli/commands_drives.py` | Create | `init`, `doctor`, `config`, `drives`, `eject` commands (`--json` support) |
| `arm/cli/commands_rip.py`, `arm/cli/commands_jobs.py` | Create | `rip`, `jobs`, `logs`, `abandon` commands |
| `arm/platform/macos_watcher.py` | Create | `DiskArbitration` (`CFRunLoop`) + `--poll` optical disc insertion/ejection watcher |
| `arm/cli/commands_watch.py`, `arm/cli/commands_service.py`, `arm/cli/commands_web.py` | Create | `watch`, `service install/uninstall/status`, `web` commands |
| `arm/runui.py`, `arm/ui/settings/settings.py`, `arm/ui/json_api.py`, `arm/ui/utils.py`, `arm/ui/settings/templates/settings/sysinfo.html` | Modify | Localhost macOS UI support, VideoToolbox UI detection, non-blocking manual rip, remove `pkill python3` |
| `Brewfile` | Create | Homebrew dependencies (`handbrake`, `ffmpeg`, `libdvdcss`, `libdiscid`, `lsdvd`, `libcdio-paranoia`, `flac`, `lame`, `cask "makemkv"`) |
| `arm_wiki/Alternate-Install-macOS.md`, `arm_wiki/Hardware-Transcode-Apple-VideoToolbox.md`, `arm_wiki/_Sidebar.md`, `arm_wiki/Config-arm.yaml.md`, `arm_wiki/MakeMKV-Info.md`, `arm_wiki/Web-Settings-System-Info.md`, `arm_wiki/Alternate-Install-macOS-UTM.md`, `README.md` | Create / Modify | Upstream-compliant wiki pages, sidebar registration, and README updates |

---

### Task 1: Unified Service Layer (`arm/core/service.py`)

**Files:**
- Create: `arm/core/service.py`
- Test: `test/unittest/test_arm_service.py`

**Interfaces:**
- Consumes: `arm/db.py`, `arm/config/config.py`, `arm/platform/`, `arm/models/`
- Produces: `ArmService` class with methods:
  - `scan_drives() -> list[dict[str, Any]]`
  - `list_drives() -> list[dict[str, Any]]`
  - `start_rip(devpath: str, mode: str | None = None, skip_transcode: bool | None = None, eject: bool | None = None, background: bool = True) -> int | subprocess.Popen`
  - `list_jobs(status: str | None = None, limit: int = 50) -> list[dict[str, Any]]`
  - `get_job(job_id: int) -> dict[str, Any] | None`
  - `select_tracks(job_id: int, track_ids: list[int]) -> None`
  - `update_job_title(job_id: int, title: str, year: str = "", video_type: str = "", imdb_id: str = "") -> None`
  - `abandon_job(job_id: int) -> bool`
  - `eject_drive(drive_id_or_devpath: str | int, mode: str = "eject") -> bool`
  - `read_log_chunk(logfile: str, offset: int = 0, file_id: str | None = None, mode: str = "full") -> dict[str, Any]`
  - `get_config() -> dict[str, Any]`
  - `update_config(patch: dict[str, Any]) -> dict[str, Any]`
  - `run_doctor() -> dict[str, Any]`

- [ ] **Step 1: Write the failing test**

```python
def test_arm_service_list_jobs_and_start_rip_spawns_module(tmp_path, monkeypatch):
    from arm.core.service import ArmService
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda cmd, **kw: spawned.append(cmd) or type("P", (), {"pid": 123})())
    svc = ArmService()
    assert svc.list_jobs() == []
    svc.start_rip("/dev/disk2", background=True)
    assert any("arm.ripper.main" in " ".join(c) for c in spawned)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_arm_service.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'arm.core.service'`

- [ ] **Step 3: Implement `ArmService` in `arm/core/service.py`**

- [ ] **Step 4: Run test + flake8 to verify it passes**

Run: `pytest test/unittest/test_arm_service.py -v && flake8 arm/core/service.py test/unittest/test_arm_service.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/core/service.py test/unittest/test_arm_service.py
git commit -m "feat(core): add unified ArmService facade for CLI and Web UI"
```

---

### Task 2: CLI Core, `init`, `doctor`, `config`, `drives`, `eject`

**Files:**
- Create: `arm/cli/__init__.py`, `arm/cli/main.py`, `arm/cli/commands_setup.py`, `arm/cli/commands_drives.py`
- Test: `test/unittest/test_cli_setup_drives.py`

**Interfaces:**
- Consumes: `arm/core/service.py`, `click`, `rich`
- Produces: `arm.cli.main:cli` (`arm init`, `arm doctor [--json]`, `arm config path|get|set|edit`, `arm drives [--scan] [--json]`, `arm eject [DRIVE] [--close|--toggle]`)

- [ ] **Step 1: Write the failing tests**

```python
def test_cli_doctor_json_and_rosetta_warning(monkeypatch):
    from click.testing import CliRunner
    from arm.cli.main import cli
    monkeypatch.setattr("arm.core.service.ArmService.run_doctor", lambda self: {"ok": False, "warnings": ["HandBrakeCLI is x86_64 under Rosetta 2"], "checks": []})
    res = CliRunner().invoke(cli, ["doctor", "--json"])
    assert res.exit_code == 0
    assert "Rosetta 2" in res.output
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_cli_setup_drives.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `arm/cli/main.py`, `commands_setup.py`, and `commands_drives.py`**
In `run_doctor()` / `doctor`: check `MakeMKV.app` (`makemkvcon`, key, `com.apple.quarantine`), Homebrew binaries (`HandBrakeCLI`, `ffmpeg`, `ffprobe`, `libdvdcss`, `libdiscid`, `lsdvd`, `cd-paranoia`, `flac`), Mach-O `arm64` slice check on Apple Silicon, VideoToolbox encoders, TCC Removable Volumes read check, and `com.apple.digihub`.

- [ ] **Step 4: Run tests + flake8 to verify it passes**

Run: `pytest test/unittest/test_cli_setup_drives.py -v && flake8 arm/cli test/unittest/test_cli_setup_drives.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/cli test/unittest/test_cli_setup_drives.py
git commit -m "feat(cli): add arm CLI root with init, doctor, config, drives, and eject commands"
```

---

### Task 3: CLI `rip`, `jobs`, `logs`, `abandon` Commands

**Files:**
- Create: `arm/cli/commands_rip.py`, `arm/cli/commands_jobs.py`
- Modify: `arm/cli/main.py`
- Test: `test/unittest/test_cli_rip_jobs.py`

**Interfaces:**
- Consumes: `arm/core/service.py`, `arm/core/progress.py`, `arm/ripper/main.py`
- Produces: `arm rip [DRIVE] [--mode auto|manual|backup|mkv] [--skip-transcode] [--no-eject] [--json]`, `arm jobs [--active|--failed|--success|--all] [--limit N] [--json]`, `arm logs <job_id_or_file> [--follow] [--arm-only]`, `arm abandon <job_id>`

- [ ] **Step 1: Write the failing tests**

```python
def test_cli_jobs_and_abandon_json(monkeypatch):
    from click.testing import CliRunner
    from arm.cli.main import cli
    monkeypatch.setattr("arm.core.service.ArmService.list_jobs", lambda self, status=None, limit=50: [{"job_id": 7, "title": "Test", "status": "active"}])
    res = CliRunner().invoke(cli, ["jobs", "--json"])
    assert res.exit_code == 0 and '"job_id": 7' in res.output
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_cli_rip_jobs.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `commands_rip.py` (with Rich progress, interactive `--mode manual` track prompt, and clean `SIGINT`/`SIGTERM` teardown) and `commands_jobs.py`**

- [ ] **Step 4: Run tests + flake8 to verify it passes**

Run: `pytest test/unittest/test_cli_rip_jobs.py -v && flake8 arm/cli test/unittest/test_cli_rip_jobs.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/cli test/unittest/test_cli_rip_jobs.py
git commit -m "feat(cli): add rip, jobs, logs, and abandon commands"
```

---

### Task 4: `DiskArbitration` Watcher & `LaunchAgent` Service

**Files:**
- Create: `arm/platform/macos_watcher.py`, `arm/cli/commands_watch.py`, `arm/cli/commands_service.py`
- Modify: `arm/platform/macos.py` (`watch_drives`), `arm/cli/main.py`
- Test: `test/unittest/test_macos_watcher_service.py`

**Interfaces:**
- Consumes: `pyobjc-framework-DiskArbitration` (optional, with `diskutil`/`ioreg` polling fallback), `arm/core/service.py`, `arm/core/locks.py`
- Produces:
  - `arm watch [--poll]`
  - `arm service install|uninstall|status [--with-web]` generating `~/Library/LaunchAgents/com.arm.agent.plist`

- [ ] **Step 1: Write the failing tests**

```python
def test_launchagent_plist_includes_homebrew_path(tmp_path):
    from arm.cli.commands_service import build_launchagent_plist
    plist = build_launchagent_plist(python_bin="/usr/bin/python3", log_dir=tmp_path, with_web=True)
    assert "/opt/homebrew/bin" in plist["EnvironmentVariables"]["PATH"]
    assert plist["RunAtLoad"] is True

def test_watcher_debounces_appeared_and_description_changed():
    from arm.platform.macos_watcher import DiscEventDebouncer
    debouncer = DiscEventDebouncer(window_sec=2.0)
    assert debouncer.should_emit("/dev/disk2", volume_path=None) is False
    assert debouncer.should_emit("/dev/disk2", volume_path="/Volumes/DVD") is True
    assert debouncer.should_emit("/dev/disk2", volume_path="/Volumes/DVD") is False
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_macos_watcher_service.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `macos_watcher.py`, `commands_watch.py`, and `commands_service.py`**

- [ ] **Step 4: Run tests + flake8 to verify it passes**

Run: `pytest test/unittest/test_macos_watcher_service.py -v && flake8 arm/platform/macos_watcher.py arm/cli test/unittest/test_macos_watcher_service.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/platform/macos_watcher.py arm/platform/macos.py arm/cli test/unittest/test_macos_watcher_service.py
git commit -m "feat(macos): add DiskArbitration watcher and LaunchAgent service commands"
```

---

### Task 5: Localhost Flask UI macOS Compatibility & `arm web`

**Files:**
- Create: `arm/cli/commands_web.py`
- Modify: `arm/cli/main.py`, `arm/runui.py`, `arm/ui/settings/settings.py`, `arm/ui/json_api.py`, `arm/ui/utils.py`, `arm/ui/settings/templates/settings/sysinfo.html`
- Test: `test/unittest/test_ui_macos_compat.py`

**Interfaces:**
- Consumes: `arm/core/service.py`, `arm/ui/__init__.py` (`create_app`)
- Produces: `arm web [--host 127.0.0.1] [--port 8080] [--open]`; macOS default `WEBSERVER_IP="127.0.0.1"`; non-blocking `GET /drive/manual/<id>` via `ArmService.start_rip`; VideoToolbox HW badge in `sysinfo.html`.

- [ ] **Step 1: Write the failing tests**

```python
def test_manual_drive_route_uses_arm_service_without_docker_wrapper(client, monkeypatch):
    called = []
    monkeypatch.setattr("arm.core.service.ArmService.start_rip", lambda self, dev, **kw: called.append((dev, kw)) or 999)
    # assert GET /drive/manual/<id> does not invoke docker_arm_wrapper.sh
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_ui_macos_compat.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `commands_web.py`, update `runui.py`, `settings.py`, `json_api.py` (remove `pkill python3`), `utils.py` (`Job()` without `"/dev/sr0"`), and `sysinfo.html`**

- [ ] **Step 4: Run tests + flake8 to verify it passes**

Run: `pytest test/unittest/test_ui_macos_compat.py test/unittest/test_login_required_routes.py -v && flake8 arm/cli arm/runui.py arm/ui --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/cli/commands_web.py arm/cli/main.py arm/runui.py arm/ui test/unittest/test_ui_macos_compat.py
git commit -m "feat(ui): add arm web command and macOS localhost Flask UI compatibility"
```

---

### Task 6: Homebrew `Brewfile` & Upstream Wiki / `README.md` Documentation

**Files:**
- Create: `Brewfile`, `arm_wiki/Alternate-Install-macOS.md`, `arm_wiki/Hardware-Transcode-Apple-VideoToolbox.md`
- Modify: `arm_wiki/_Sidebar.md`, `arm_wiki/Config-arm.yaml.md`, `arm_wiki/MakeMKV-Info.md`, `arm_wiki/Web-Settings-System-Info.md`, `arm_wiki/Alternate-Install-macOS-UTM.md`, `README.md`

- [ ] **Step 1: Create `Brewfile` with Homebrew formulae & `cask "makemkv"`**
- [ ] **Step 2: Author `arm_wiki/Alternate-Install-macOS.md` and `arm_wiki/Hardware-Transcode-Apple-VideoToolbox.md`**
- [ ] **Step 3: Register both pages in `arm_wiki/_Sidebar.md` and update `Config-arm.yaml.md`, `MakeMKV-Info.md`, `Web-Settings-System-Info.md`, `Alternate-Install-macOS-UTM.md`, and `README.md`**
- [ ] **Step 4: Verify all markdown links in `arm_wiki/_Sidebar.md` resolve to existing files in `arm_wiki/`**
- [ ] **Step 5: Commit**

```bash
git add Brewfile arm_wiki/ README.md
git commit -m "docs: add Brewfile, macOS wiki guides, sidebar links, and README updates"
```

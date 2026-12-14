# Milestone 1: Cross-Platform Core, Config, DB & Test Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Decouple ARM's database, models, configuration, and metadata from Flask and Linux `pyudev` while preserving 100% Linux/Docker backwards compatibility and enabling cross-platform `pytest` CI on Ubuntu and macOS.

**Architecture:** Extract a standalone SQLAlchemy + Alembic layer (`arm/db.py`), lazy OS-aware configuration (`arm/config/config.py`), and shared core helpers (`arm/core/`). Turn `arm/ui/` into a lazy `create_app()` factory while keeping backwards-compatible `from arm.ui import db, app` shims so Linux/Docker entrypoints work unchanged.

**Tech Stack:** Python 3.9–3.12, SQLAlchemy (1.4/2.0 compatible `declarative_base`), Alembic (batch mode for SQLite), `platformdirs`, `psutil`, Flask (optional `[web]` extra), `pytest`, `flake8`.

**Spec:** [2026-12-13-macos-support-design.md](file:///Users/trekkie/projects/automatic-ripping-machine/docs/superpowers/specs/2026-12-13-macos-support-design.md)

## Global Constraints

- Python compatibility: `3.9` through `3.12`; every `.py` file uses `from __future__ import annotations`; no Python 3.10+ `match/case` or 3.11+ `tomllib` without fallback.
- Linting: every `.py` file passes `flake8 . --max-complexity=15 --max-line-length=120 --show-source --statistics`.
- Keep `requirements.txt` untouched for Linux/Docker CI; do NOT manually edit `VERSION`.
- Forward Alembic migrations only from current head `edf2272c0a9d` with `with op.batch_alter_table(...)` for SQLite compatibility.
- Preserve existing Linux/Docker imports (`from arm.ui import db, app`, `arm/ripper/main.py -d sr0`, `arm/runui.py`).

## Review Focus

- Importing `arm.config.config` when `ABCDE_CONFIG_FILE` does not exist on disk must return `""` for `abcde_config` instead of raising `FileNotFoundError` (pinned in Task 3).
- Running `alembic upgrade head` on an existing SQLite DB with `PRAGMA journal_mode=WAL` and concurrent reader/writer sessions must succeed via `batch_alter_table` without `OperationalError: database is locked` (pinned in Tasks 1–2).
- `SystemInfo.get_cpu_info()` and `ServerUtil.get_cpu_temp()` on Darwin must return decoded `str` (not `bytes`) and handle missing `psutil.sensors_temperatures` without raising `AttributeError` (pinned in Tasks 5–6).
- `Job.get_pid()` / `clean_old_jobs()` must validate process liveness across separate Python processes (`PYTHONHASHSEED` randomized) without relying on `hash(psutil.Process)` (pinned in Task 5).
- Importing `arm.models` or running `pytest` on a clean macOS host with no `/etc/arm/config/arm.yaml` and no `pyudev` installed must succeed without `ImportError` or `FileNotFoundError` (pinned in Tasks 5 & 7).

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `arm/db.py` | Create | Standalone SQLAlchemy `Base`, lazy engine/session, SQLite WAL pragmas, Flask-free Alembic helpers |
| `arm/migrations/env.py` | Modify | Support standalone `sqlalchemy.url` + `render_as_batch=True` alongside Flask `current_app` fallback |
| `arm/migrations/versions/<rev>_macos_schema_prep.py` | Create | Forward migration from `edf2272c0a9d` widening columns and adding `Job` progress fields |
| `arm/config/comments.json` | Move from `arm/ui/comments.json` | Config comments dictionary owned by `arm/config` |
| `arm/config/config.py` | Modify | Lazy OS-aware config loader (`platformdirs` on macOS, `/etc/arm/config` on Linux); stop import-time rewrite |
| `arm/core/__init__.py` | Create | Core package marker |
| `arm/core/constants.py` | Move from `arm/ui/constants.py` | Shared notification/status constants (re-exported by `arm/ui/constants.py`) |
| `arm/core/metadata.py` | Move from `arm/ui/metadata.py` | Flask-free OMDb/TMDb client using stdlib `logging` (re-exported by `arm/ui/metadata.py`) |
| `arm/core/utils.py` | Create | Consolidated `get_local_ip`, `database_updater`, `job_dupe_check`, `clean_for_filename`, `terminate_process` |
| `arm/models/*.py` | Modify | Inherit `arm.db.Base`; remove top-level `pyudev`/`fcntl`/Flask-Login hard deps; fix Darwin `sysctl` & PID check |
| `arm/ui/__init__.py`, `arm/ui/routes.py`, `arm/ui/auth/auth.py`, `arm/ui/database/database.py`, `arm/ui/history/history.py`, `arm/ui/settings/ServerUtil.py`, `arm/ui/utils.py` | Modify | Lazy `create_app()` factory + compat `app`/`db` shim; consolidate `LoginManager`; fix macOS `ServerUtil` & `uid/gid` |
| `arm/runui.py`, `arm/ripper/utils.py` | Modify | Replace `netifaces` with `arm.core.utils.get_local_ip()` |
| `pyproject.toml` | Create | Package metadata, optional extras (`[macos]`, `[linux]`, `[web]`, `[dev]`), `arm` console script |
| `test/conftest.py`, `test/unittest/*.py` | Create / Modify | Isolated `tmp_path` DB/config/log fixtures; remove `/opt/arm` `sys.path` hardcodes |
| `.github/workflows/main.yml` | Modify | Run `pytest` + `flake8` matrix on `ubuntu-24.04` and `macos-14` (Python 3.9–3.12) |

---

### Task 1: Standalone DB & SQLite WAL Layer (`arm/db.py`, `arm/migrations/env.py`)

**Files:**
- Create: `arm/db.py`
- Modify: `arm/migrations/env.py`
- Test: `test/unittest/test_db_standalone.py`

**Interfaces:**
- Consumes: `sqlalchemy`, `alembic`
- Produces:
  - `Base = declarative_base()`
  - `init_db(db_url: str) -> Engine`
  - `get_engine() -> Engine`
  - `get_session() -> scoped_session`
  - `session_scope() -> Iterator[Session]`
  - `run_migrations(db_url: str, migrations_dir: str | Path) -> None`
  - `get_db_revision(db_url: str) -> str | None`
  - `get_head_revision(migrations_dir: str | Path) -> str | None`

- [ ] **Step 1: Write the failing test**

```python
def test_init_db_enables_sqlite_wal_and_concurrent_access(tmp_path):
    from arm.db import init_db, get_session, session_scope
    db_path = tmp_path / "arm.db"
    engine = init_db(f"sqlite:///{db_path}")
    with engine.connect() as conn:
        mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
    assert mode.lower() == "wal"
    with session_scope() as session:
        assert session is get_session()()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_db_standalone.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'arm.db'`

- [ ] **Step 3: Implement `arm/db.py` and update `arm/migrations/env.py`**
In `arm/db.py`: use `sqlalchemy.orm.declarative_base()`, attach a `@event.listens_for(engine, "connect")` listener for SQLite URLs setting `PRAGMA journal_mode=WAL;`, `PRAGMA busy_timeout=5000;`, `PRAGMA foreign_keys=ON;`, and implement `run_migrations` using `alembic.config.Config` + `alembic.command.upgrade`. In `arm/migrations/env.py`: read `config.get_main_option("sqlalchemy.url")` first and only fall back to `flask.current_app` if unset; pass `render_as_batch=True` when dialect is `sqlite`.

- [ ] **Step 4: Run test + flake8 to verify it passes**

Run: `pytest test/unittest/test_db_standalone.py -v && flake8 arm/db.py arm/migrations/env.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/db.py arm/migrations/env.py test/unittest/test_db_standalone.py
git commit -m "feat(core): add standalone SQLAlchemy WAL db layer and Flask-free Alembic support"
```

---

### Task 2: Forward Alembic Migration for macOS Schema Prep

**Files:**
- Create: `arm/migrations/versions/a1b2c3d4e5f6_macos_schema_prep.py` (generate via `alembic revision` or matching hex ID with `down_revision = "edf2272c0a9d"`)
- Test: `test/unittest/test_migrations_macos_prep.py`

**Interfaces:**
- Consumes: `arm/db.py` (`run_migrations`, `get_db_revision`, `get_head_revision`)
- Produces: Alembic head revision widening `job.devpath` (`String(64)`), `job.mountpoint` (`String(255)`), `system_drives.connection` (`String(32)`), `system_info.cpu` (`String(100)`), and adding nullable `job.progress_percent` (`Float`), `job.eta` (`String(64)`), `job.current_track` (`String(64)`).

- [ ] **Step 1: Write the failing test**

```python
def test_migrations_upgrade_from_empty_sqlite_to_head(tmp_path):
    from arm.db import run_migrations, get_db_revision, get_head_revision
    db_url = f"sqlite:///{tmp_path / 'mig.db'}"
    run_migrations(db_url, "arm/migrations")
    assert get_db_revision(db_url) == get_head_revision("arm/migrations")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_migrations_macos_prep.py -v`
Expected: FAIL or missing new columns when inspected via `sqlalchemy.inspect(engine).get_columns("job")`

- [ ] **Step 3: Create forward migration from `edf2272c0a9d` using `op.batch_alter_table`**
Implement `upgrade()` and `downgrade()` with `with op.batch_alter_table(...)` for `job`, `system_drives`, and `system_info`, and assert the new columns and lengths in `test_migrations_macos_prep.py`.

- [ ] **Step 4: Run test + flake8 to verify it passes**

Run: `pytest test/unittest/test_migrations_macos_prep.py -v && flake8 test/unittest/test_migrations_macos_prep.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/migrations/versions/*macos_schema_prep.py test/unittest/test_migrations_macos_prep.py
git commit -m "feat(db): add Alembic migration for macOS paths and structured job progress"
```

---

### Task 3: Lazy, OS-Aware Configuration (`arm/config/`)

**Files:**
- Move: `arm/ui/comments.json` -> `arm/config/comments.json`
- Modify: `arm/config/config.py`
- Test: `test/unittest/test_config_lazy.py`

**Interfaces:**
- Consumes: `platformdirs`, `yaml`
- Produces:
  - `ArmConfigPaths` dataclass (`config_dir`, `arm_yaml`, `apprise_yaml`, `abcde_conf`, `db_file`, `log_dir`, `runtime_dir`, `raw_dir`, `transcode_dir`, `completed_dir`, `music_dir`)
  - `default_config_paths(platform_name: str | None = None) -> ArmConfigPaths`
  - `load_config(config_path: str | Path | None = None) -> dict[str, Any]`
  - `get_config() -> dict[str, Any]`
  - `reload_config(config_path: str | Path | None = None) -> dict[str, Any]`
  - `write_arm_config(config: dict[str, Any], target_path: str | Path) -> None`

- [ ] **Step 1: Write the failing tests**

```python
def test_import_config_without_existing_files_or_abcde(tmp_path, monkeypatch):
    monkeypatch.setenv("ARM_CONFIG_FILE", str(tmp_path / "missing.yaml"))
    import arm.config.config as cfg
    assert isinstance(cfg.get_config(), dict)
    assert cfg.abcde_config == ""

def test_default_config_paths_macos_vs_linux():
    from arm.config.config import default_config_paths
    mac = default_config_paths("darwin")
    lin = default_config_paths("linux")
    assert "Application Support/ARM" in str(mac.arm_yaml)
    assert str(lin.arm_yaml) == "/etc/arm/config/arm.yaml"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_config_lazy.py -v`
Expected: FAIL (`FileNotFoundError` on import or missing `default_config_paths`)

- [ ] **Step 3: Move `comments.json` and refactor `arm/config/config.py`**
Remove import-time `open(arm_config_path, "w")` rewrite; make `_load_abcde` return `""` when missing; implement `default_config_paths`, `load_config`, `get_config`, `reload_config`, `write_arm_config`, and lazy module-level proxies for `arm_config`/`apprise_config`/`abcde_config`.

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_config_lazy.py -v && flake8 arm/config/config.py test/unittest/test_config_lazy.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/config/comments.json arm/config/config.py test/unittest/test_config_lazy.py
git rm --cached arm/ui/comments.json 2>/dev/null || true
git commit -m "feat(config): make config loading lazy, OS-aware, and abcde-optional"
```

---

### Task 4: Core Extractions & Stdlib Networking (`arm/core/`)

**Files:**
- Create: `arm/core/__init__.py`, `arm/core/utils.py`
- Move: `arm/ui/constants.py` -> `arm/core/constants.py` (leave thin re-export in `arm/ui/constants.py`)
- Move: `arm/ui/metadata.py` -> `arm/core/metadata.py` (leave thin re-export in `arm/ui/metadata.py`)
- Modify: `arm/runui.py`, `arm/ripper/utils.py`, `arm/ripper/identify.py`, `arm/ripper/main.py`, `arm/ripper/arm_ripper.py`
- Test: `test/unittest/test_core_extractions.py`

**Interfaces:**
- Produces:
  - `arm.core.metadata.tmdb_search`, `arm.core.metadata.call_omdb_api` (using `logging.getLogger(__name__)`, zero `arm.ui` import)
  - `arm.core.constants.*`
  - `arm.core.utils.get_local_ip() -> str` (pure stdlib `socket`, replacing `netifaces`)
  - `arm.core.utils.clean_for_filename(string: str) -> str`
  - `arm.core.utils.terminate_process_tree(pid: int, timeout: float = 5.0) -> None`

- [ ] **Step 1: Write the failing test**

```python
def test_core_metadata_and_ip_import_without_flask():
    from arm.core import metadata, constants, utils
    ip = utils.get_local_ip()
    assert isinstance(ip, str) and len(ip) > 0
    assert hasattr(metadata, "tmdb_search") and hasattr(constants, "NOTIFY_TITLE")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest test/unittest/test_core_extractions.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'arm.core'`

- [ ] **Step 3: Implement `arm/core/` extractions and replace `netifaces`**
Move `constants.py` and `metadata.py` into `arm/core/`, keep re-export shims in `arm/ui/`, replace `netifaces` calls in `arm/runui.py` and `arm/ripper/utils.py` with `get_local_ip()`, and update `arm/ripper/{identify,main,arm_ripper}.py` imports.

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_core_extractions.py test/unittest/test_metadata_timeouts.py -v && flake8 arm/core arm/runui.py arm/ripper/identify.py arm/ripper/main.py arm/ripper/arm_ripper.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/core arm/ui/constants.py arm/ui/metadata.py arm/runui.py arm/ripper test/unittest/test_core_extractions.py
git commit -m "refactor(core): extract metadata, constants, and stdlib networking from arm.ui"
```

---

### Task 5: Decouple All 9 SQLAlchemy Models from Flask & Linux Imports (`arm/models/`)

**Files:**
- Modify: `arm/models/__init__.py`, `arm/models/job.py`, `arm/models/track.py`, `arm/models/config.py`, `arm/models/system_drives.py`, `arm/models/system_info.py`, `arm/models/ui_settings.py`, `arm/models/notifications.py`, `arm/models/user.py`, `arm/models/alembic_version.py`
- Modify: `arm/ripper/utils.py` (`clean_old_jobs`)
- Test: `test/unittest/test_models_decoupled.py`

**Interfaces:**
- Consumes: `arm/db.py` (`Base`, `get_session`)
- Produces:
  - All 9 models importable without Flask or `pyudev`
  - `Job(devpath: str | None = None)`
  - `Job.is_process_alive() -> bool` (using `psutil.Process(pid).create_time()` stored as `int` in `pid_hash`, avoiding `PYTHONHASHSEED`)
  - `SystemInfo.get_cpu_info()` returning `str` on Darwin

- [ ] **Step 1: Write the failing tests**

```python
def test_models_import_without_pyudev_or_flask(monkeypatch):
    monkeypatch.setitem(sys.modules, "pyudev", None)
    from arm.models.job import Job
    from arm.models.user import User
    job = Job()
    assert job.devpath is None
    assert hasattr(User, "is_authenticated")

def test_darwin_cpu_info_returns_str(monkeypatch):
    from arm.models.system_info import SystemInfo
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("subprocess.check_output", lambda *a, **kw: b"Apple M2 Max\n")
    info = SystemInfo.__new__(SystemInfo)
    info.get_cpu_info()
    assert info.cpu == "Apple M2 Max"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_models_decoupled.py -v`
Expected: FAIL (`from arm.ui import db` / `import pyudev` / `bytes` != `str`)

- [ ] **Step 3: Refactor `arm/models/*.py` and `clean_old_jobs()`**
Switch all 9 models to `from arm.db import Base, get_session` (add `query = get_session().query_property()`), guard `pyudev` and `fcntl` behind lazy/platform hooks (removed completely in Milestone 2), fix `Job(devpath=None)`, fix `pid_hash` to `int(proc.create_time())`, and `.decode("utf-8").strip()` in `SystemInfo.get_cpu_info()`.

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_models_decoupled.py -v && flake8 arm/models arm/ripper/utils.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/models arm/ripper/utils.py test/unittest/test_models_decoupled.py
git commit -m "refactor(models): decouple SQLAlchemy models from Flask/pyudev and fix Darwin sysctl/PID"
```

---

### Task 6: Lazy Flask UI Factory & macOS UI Crash Fixes (`arm/ui/`)

**Files:**
- Modify: `arm/ui/__init__.py`, `arm/ui/routes.py`, `arm/ui/auth/auth.py`, `arm/ui/database/database.py`, `arm/ui/history/history.py`, `arm/ui/settings/ServerUtil.py`, `arm/ui/utils.py`, `arm/runui.py`
- Test: `test/unittest/test_ui_factory_macos.py`

**Interfaces:**
- Consumes: `arm/db.py`, `arm/config/config.py`, `arm/core/`
- Produces:
  - `arm.ui.create_app(config_path: str | Path | None = None) -> Flask`
  - Backwards-compatible lazy `app` and `db` proxies in `arm/ui/__init__.py`

- [ ] **Step 1: Write the failing tests**

```python
def test_server_util_cpu_temp_missing_sensors(monkeypatch):
    from arm.ui.settings.ServerUtil import ServerUtil
    monkeypatch.delattr("psutil.sensors_temperatures", raising=False)
    su = ServerUtil.__new__(ServerUtil)
    su.get_cpu_temp()  # must not raise AttributeError

def test_create_app_registers_blueprints_without_import_side_effects(tmp_path, monkeypatch):
    monkeypatch.setenv("ARM_CONFIG_FILE", str(tmp_path / "arm.yaml"))
    from arm.ui import create_app
    app = create_app()
    assert "route_jobs" in app.blueprints
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest test/unittest/test_ui_factory_macos.py -v`
Expected: FAIL (`AttributeError` on `sensors_temperatures` or missing `create_app`)

- [ ] **Step 3: Implement `create_app()` and fix macOS UI crashes**
Move blueprint registration, `dictConfig`, `init_db`, and single `LoginManager` setup into `create_app()`; remove import-time `app.app_context().push()` / `arm_db_cfg()` from `database.py`/`history.py`/`routes.py` (run inside `create_app` / `startup()`); guard `ServerUtil.get_cpu_temp()`; `.decode()` `arm/ui/utils.py:761`; default `fix_permissions` uid/gid to `os.getuid()`/`os.getgid()`.

- [ ] **Step 4: Run tests + flake8 to verify they pass**

Run: `pytest test/unittest/test_ui_factory_macos.py test/unittest/test_login_required_routes.py test/unittest/test_flash_escaping.py -v && flake8 arm/ui arm/runui.py --max-complexity=15 --max-line-length=120`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add arm/ui arm/runui.py test/unittest/test_ui_factory_macos.py
git commit -m "refactor(ui): convert Flask UI to lazy create_app() factory and fix macOS crashes"
```

---

### Task 7: Packaging (`pyproject.toml`), Isolated Test Harness (`conftest.py`), and Cross-Platform CI

**Files:**
- Create: `pyproject.toml`, `test/conftest.py`
- Modify: `test/unittest/test_small_crash_fixes.py`, `test/unittest/test_ripper_ARMInfo.py`, `test/unittest/test_ripper_main_empty_drive.py`, `test/unittest/test_ripper_makemkv_output_checker.py`, `test/unittest/test_ripper_musicbrainz_releases.py`, `test/unittest/test_ripper_processhandler.py`, `test/unittest/test_ripper_utils_file_matching.py`, `.github/workflows/main.yml`

**Interfaces:**
- Produces:
  - `pip install -e ".[macos,web,dev]"` (macOS) and `pip install -e ".[linux,web,dev]"` (Linux)
  - `test/conftest.py` autouse fixture isolating `ARM_CONFIG_FILE`, `DBFILE`, and `LOGPATH` per test in `tmp_path`
  - GitHub Actions `test-macos` job (`macos-14`, Python 3.9–3.12) + `pytest` step in `test-armui` (`ubuntu-24.04`)

- [ ] **Step 1: Create `pyproject.toml` and `test/conftest.py`; remove `/opt/arm` `sys.path` hardcodes in existing tests**

- [ ] **Step 2: Run full test suite locally on macOS**

Run: `pytest test/unittest -v`
Expected: All platform-independent and macOS tests PASS without touching `/etc/arm` or `/home/arm`.

- [ ] **Step 3: Update `.github/workflows/main.yml` to add `pytest` on Ubuntu and a `macos-14` Python 3.9–3.12 matrix (`flake8` + `pytest`)**

- [ ] **Step 4: Run `flake8` across the entire repo**

Run: `flake8 . --max-complexity=15 --max-line-length=120 --show-source --statistics`
Expected: 0 errors

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml test/ .github/workflows/main.yml
git commit -m "ci(test): add pyproject.toml, isolated pytest fixtures, and Ubuntu+macOS CI matrix"
```

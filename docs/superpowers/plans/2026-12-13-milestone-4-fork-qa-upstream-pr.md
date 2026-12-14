# Milestone 4: Fork QA, Hardware Verification & Upstream PR Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Establish the repeatable fork-first QA, real-hardware optical disc verification, upstream rebase/sync, and clean stacked-PR submission workflow into `automatic-ripping-machine/automatic-ripping-machine`.

**Architecture:** Keep `main` strictly synced with `upstream/main`, develop and run full QA on `feat/macos-support` in `origin`, verify all automated + real-hardware + hygiene gates, then cut clean upstream PR branches (`pr/1-*`, `pr/2-*`, `pr/3-*`) excluding fork-local `docs/superpowers/` files and leaving `VERSION` untouched.

**Tech Stack:** Git, GitHub Actions (`ubuntu-24.04` + `macos-14`), Docker, `flake8`, `pytest`, macOS Apple Silicon & Intel optical hardware.

**Spec:** [2026-12-13-macos-support-design.md](file:///Users/trekkie/projects/automatic-ripping-machine/docs/superpowers/specs/2026-12-13-macos-support-design.md)

## Global Constraints

- Never commit `docs/superpowers/` files to any upstream PR branch.
- Never manually edit `VERSION` in PR commits; upstream GitHub Actions manages SemVer from `[FEATURE]` / `[BUGFIX]` PR titles.
- Every new `arm_wiki/*.md` page must be registered in `arm_wiki/_Sidebar.md` (`arm_wiki/Contribute-Wiki.md`).
- `flake8 . --max-complexity=15 --max-line-length=120 --show-source --statistics` must pass with 0 errors.

## Review Focus

- Accidentally leaking `docs/superpowers/` specs/plans into an upstream PR branch: automated hygiene script must fail if `git diff --name-only upstream/main...HEAD` includes `docs/superpowers/` (pinned in Task 2).
- Manually modifying `VERSION` breaking upstream's `[FEATURE]` / `[BUGFIX]` SemVer workflow: hygiene script must fail if `VERSION` is modified in any PR diff (pinned in Task 2).
- Adding a new `arm_wiki/*.md` file without registering it in `arm_wiki/_Sidebar.md`: hygiene script must fail on unregistered wiki pages (pinned in Task 2).
- Uninitialized `arm-dependencies` submodule causing false negatives in local Linux/Docker parity checks: QA workflow must verify `git submodule status` / Docker build (pinned in Task 3).
- Upstream `main` merging a new Alembic migration while `feat/macos-support` is open, causing a dual-head Alembic conflict: sync protocol must re-check `alembic heads` before cutting PR branches (pinned in Tasks 1 & 5).

---

## File Structure

| File | Action | Responsibility |
|---|---|---|
| `docs/superpowers/scripts/check_pr_hygiene.sh` | Create (fork-local only) | Automated PR hygiene & `Contribute-Wiki.md` / `Contribute.md` gate |
| `docs/superpowers/qa/macos-hardware-qa-checklist.md` | Create (fork-local only) | Real-hardware optical disc sign-off checklist (Apple Silicon + Intel) |

---

### Task 1: Document & Verify Fork Branch Topology (`main`, `feat/macos-support`, `pr/*`)

- [ ] **Step 1: Verify remotes (`origin` = fork, `upstream` = `automatic-ripping-machine/automatic-ripping-machine`)**

Run: `git remote -v`
Expected: `origin` and `upstream` configured as expected.

- [ ] **Step 2: Sync `main` fast-forward only from `upstream/main` and verify single Alembic head**

Run: `git fetch upstream && git merge-base --is-ancestor main upstream/main`
Expected: Exit code `0` (clean fast-forward ancestry).

---

### Task 2: Fork-Local PR Hygiene Gate Script (`docs/superpowers/scripts/check_pr_hygiene.sh`)

**Files:**
- Create: `docs/superpowers/scripts/check_pr_hygiene.sh` (fork-local only; never cherry-picked to `pr/*`)

- [ ] **Step 1: Write `docs/superpowers/scripts/check_pr_hygiene.sh`**
Script checks against a base ref (default `upstream/main`):
1. Zero files under `docs/superpowers/` in `git diff --name-only "$BASE"...HEAD`.
2. `VERSION` is NOT in `git diff --name-only "$BASE"...HEAD`.
3. `flake8 . --max-complexity=15 --max-line-length=120 --show-source --statistics` exits `0`.
4. `pytest test/unittest -v` exits `0`.
5. Any added `arm_wiki/*.md` file (excluding `_Sidebar.md`) has its basename (without `.md`) referenced in `arm_wiki/_Sidebar.md`.
6. Check `alembic` has exactly 1 head revision (no dual-head conflict).

- [ ] **Step 2: Make executable and test against current `feat/macos-support` branch**

Run: `chmod +x docs/superpowers/scripts/check_pr_hygiene.sh && bash -n docs/superpowers/scripts/check_pr_hygiene.sh`
Expected: Exit code `0` (valid shell syntax).

- [ ] **Step 3: Commit**

```bash
git add docs/superpowers/scripts/check_pr_hygiene.sh
git commit -m "chore(qa): add fork-local upstream PR hygiene check script"
```

---

### Task 3: Fork CI Matrix & Linux/Docker Regression Gate

- [ ] **Step 1: Push `feat/macos-support` to `origin` and verify GitHub Actions `ubuntu-24.04` + `macos-14` matrix (Python 3.9–3.12)**

Run: `git push -u origin feat/macos-support`
Expected: Both `test-armui` (`ubuntu-24.04`) and `test-macos` (`macos-14`) workflows pass across Python 3.9–3.12.

- [ ] **Step 2: Verify Linux Docker image build (`Dockerfile`) on fork/local Docker**

Run: `docker build -t arm-macos-pr-check .`
Expected: Image builds cleanly with zero regressions to Linux/Docker setup.

---

### Task 4: Real-Hardware macOS Optical Disc QA Checklist

**Files:**
- Create: `docs/superpowers/qa/macos-hardware-qa-checklist.md` (fork-local only)

- [ ] **Step 1: Create `docs/superpowers/qa/macos-hardware-qa-checklist.md`** covering sign-off rows (Apple Silicon + Intel) for:
  1. `arm init` + `arm doctor --json` (native `arm64` slices, MakeMKV.app key, TCC Removable Volumes, VideoToolbox).
  2. **DVD (Standard)** & **DVD (Track-99)** (`PREVENT_99: true` and `false`).
  3. **Blu-ray (1080p)** & **UHD 4K Blu-ray** (`MakeMKV.app` + `HandBrakeCLI` `vt_h265` / `vt_h265_10bit` + `ffmpeg` `hevc_videotoolbox`).
  4. **Audio CD** (`libdiscid` + MusicBrainz + native `cd-paranoia` + `flac` + `mutagen` + Cover Art Archive; plus missing-metadata fallback).
  5. **Data / ISO** (`diskutil unmountDisk` + `dd bs=2048` and `hdiutil`).
  6. **`arm watch` + `LaunchAgent`** (automatic rip on insertion, `caffeinate -is` sleep inhibition, duplicate-trigger `flock` guard, auto-eject).
  7. **`arm web` (Localhost Flask UI)** on `127.0.0.1:8080` (Apple Silicon CPU/RAM, VideoToolbox badge, non-blocking manual rip, eject, live log viewer, settings save).

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/qa/macos-hardware-qa-checklist.md
git commit -m "docs(qa): add real-hardware macOS optical disc QA checklist"
```

---

### Task 5: Stacked Upstream PR Extraction & Submission Workflow

- [ ] **Step 1: Cut clean PR 1 branch from `upstream/main`** (cherry-picking or applying only Milestone 1 commits, excluding `docs/superpowers/`):
  - Branch: `pr/1-core-db-config-foundation`
  - Run: `docs/superpowers/scripts/check_pr_hygiene.sh upstream/main`
  - Push to `origin` and open PR against `upstream/main` titled:
    `[FEATURE] Decouple ARM core DB/config/metadata and add cross-platform pytest CI`
- [ ] **Step 2: After PR 1 merges, fast-forward `main` to `upstream/main`, rebase & hygiene-check PR 2 (`pr/2-platform-macos-backend`), and submit:**
  - Title: `[FEATURE] Add platform abstraction layer and native macOS media ripping backend`
- [ ] **Step 3: After PR 2 merges, fast-forward `main` to `upstream/main`, rebase & hygiene-check PR 3 (`pr/3-macos-cli-watcher-ui-docs`), and submit:**
  - Title: `[FEATURE] Add macOS CLI, DiskArbitration watcher, localhost UI support, and macOS wiki docs`

# macOS Real-Hardware Optical Disc QA Checklist

Use this fork-local checklist to verify end-to-end behavior on physical macOS hardware (Apple Silicon `arm64` and Intel `x86_64`) before cutting upstream PR branches (`pr/1-*`, `pr/2-*`, `pr/3-*`).

## Environment & Prerequisites

- [x] Install Homebrew dependencies: `brew bundle` (from repo `Brewfile`)
- [x] Download MakeMKV from https://www.makemkv.com/download/, drag `MakeMKV.app` to `/Applications/`, and approve Gatekeeper (open once / System Settings → Privacy & Security)
- [x] Create venv and install editable package via `uv`: `uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e ".[macos,web,dev]"`
- [x] Run `arm init` and confirm config/DB/logs created under `~/Library/Application Support/ARM/` and `~/Library/Logs/ARM/`
- [x] Run `arm doctor --json` and verify:
  - [x] `arm64` native slices for `HandBrakeCLI`, `ffmpeg`, `makemkvcon` (no Rosetta 2 warnings on Apple Silicon)
  - [x] `videotoolbox` encoders detected (`vt_h264`, `vt_h265`, `vt_h265_10bit`)
  - [x] `libdvdcss` and `libdiscid` found
  - [x] `cd-paranoia`, `flac`, `lsdvd`, `drutil`, `diskutil` found
  - [x] `tcc_volumes` passes (Removable Volumes / Full Disk Access)
  - [x] `digihub` auto-open actions disabled (Music / DVD Player set to Ignore)

## Optical Media Matrix

| Scenario | Apple Silicon (`arm64`) | Intel (`x86_64`) | Notes / Verification |
|---|---|---|---|
| **DVD (Standard)** | [x] Pass | [ ] Pass | Verified on `Baby Neptune` (Job #2, `disctype=dvd`, `0:13:14`, `H.265 10-bit (VideoToolbox)` HEVC+AAC MKVs verified via `ffprobe`, auto-ejected) |
| **DVD (Track-99 DRM)** | [ ] Pass | [ ] Pass | `PREVENT_99: true` rejects cleanly; `PREVENT_99: false` falls back to MakeMKV |
| **Blu-ray (1080p)** | [x] Pass | [ ] Pass | Verified on `STAR TREK TNG S1 D1` (Job #5, `disctype=bluray`, `1:55:32`, 5 tracks / ~59 GB raw MakeMKV -> 5 `H.265 10-bit (VideoToolbox)` `hevc Main 10` 1080p + AAC MKVs verified via `ffprobe`, raw cleaned, auto-ejected; disc had no `bdmt_eng.xml`) |
| **UHD 4K Blu-ray** | [ ] Pass | [ ] Pass | LibreDrive `MakeMKV.app` rip, `ffprobe` >= 2160p triggers `HB_PRESET_UHD` |
| **Audio CD (Native)** | [x] Pass | [ ] Pass | Verified on `Mary Spender — Songbook Volumes III & IV` (Job #7, `disctype=music`, `0:12:52`, `libdiscid` + MusicBrainz + CAA cover art, `cd-paranoia -B` -> 18 lossless `44.1kHz/16-bit` FLACs / `320.91 MB` in `completed/music/Mary Spender/Songbook Volumes III & IV/` with `ARTIST`/`ALBUM`/`DATE`/cover art tags, `job.path` and `track.filesize` persisted, raw cleaned, auto-ejected) |
| **Audio CD (No Match)** | [ ] Pass | [ ] Pass | Missing MusicBrainz match falls back to `Unknown Artist/Unknown Album` without error |
| **Data / ISO (`dd`)** | [x] Pass | [ ] Pass | Verified on `DVDVolume` (Side B DVD-Audio `AUDIO_TS`, Job #4, `disctype=data`, `0:18:51`, BSD `dd bs=2048` -> valid `3.5G` UDF 1.5 `.iso`, raw cleaned, auto-ejected) |
| **Data / ISO (`hdiutil`)** | [ ] Pass | [ ] Pass | `DATA_RIP_METHOD: hdiutil` produces valid `.iso` via `hdiutil makehybrid` |

## Watcher, Service & Localhost UI

- [ ] `arm rip` foreground Rich progress bar updates smoothly; `Ctrl+C` (`SIGINT`) marks job `fail`, releases `flock`, and respects `AUTO_EJECT` / `--no-eject`
- [x] `arm watch` (`DiskArbitration`) detects disc insertion, auto-scans unknown USB drive if needed, spawns ripper, and rejects duplicate trigger via `flock`
- [ ] `caffeinate -is` stays active during rip/transcode and exits cleanly on completion
- [x] `arm service install` / `status` / `uninstall` installs `com.arm.agent` `LaunchAgent` with `/opt/homebrew/bin` + `/usr/sbin` in `PATH`
- [x] `arm web` starts on `127.0.0.1:8080`, `admin`/`password` login works after `arm init`, `sysinfo` shows Apple VideoToolbox badge, manual rip button spawns non-blocking job, log viewer streams live logs

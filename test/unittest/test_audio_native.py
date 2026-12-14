"""Unit tests for the native Apple Silicon audio CD ripper."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


def test_resolve_audio_ripper_defaults():
    from arm.ripper.audio_native import resolve_audio_ripper

    assert resolve_audio_ripper("darwin", "auto") == "native"
    assert resolve_audio_ripper("linux", "auto") == "abcde"
    assert resolve_audio_ripper("darwin", "abcde") == "abcde"
    assert resolve_audio_ripper("linux", "native") == "native"


def test_rip_audio_native_handles_missing_musicbrainz_metadata(tmp_path):
    from arm.ripper.audio_native import sanitize_album_dir

    out = sanitize_album_dir(tmp_path, artist="", album="")
    assert out == tmp_path / "Unknown Artist" / "Unknown Album"

    sanitized = sanitize_album_dir(tmp_path, artist="AC/DC", album="Back: In Black?")
    assert sanitized == tmp_path / "AC_DC" / "Back_ In Black_"


def test_rip_audio_native_full_pipeline_flac(tmp_path, monkeypatch):
    from arm.ripper import audio_native
    from arm.config import config as cfg

    raw_dir = tmp_path / "raw"
    completed_dir = tmp_path / "completed"
    log_dir = tmp_path / "logs"
    raw_dir.mkdir(exist_ok=True)
    completed_dir.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)

    monkeypatch.setitem(cfg.arm_config, "AUDIO_FORMAT", "flac")
    monkeypatch.setitem(cfg.arm_config, "RAW_PATH", str(raw_dir))
    monkeypatch.setitem(cfg.arm_config, "COMPLETED_PATH", str(completed_dir))

    mock_platform = MagicMock()
    monkeypatch.setattr(audio_native, "get_platform", lambda: mock_platform)
    monkeypatch.setattr(audio_native, "database_updater", lambda args, job: None)

    tagged_calls = []
    monkeypatch.setattr(
        audio_native,
        "tag_audio_file",
        lambda path, **kwargs: tagged_calls.append((path, kwargs)),
    )

    def fake_run(cmd, cwd=None, stdout=None, stderr=None, check=False, **kwargs):
        exe = cmd[0]
        if exe == "cd-paranoia":
            assert "-B" in cmd
            assert ("/dev/rdisk4" in cmd) or ("/dev/disk4" in cmd)
            (Path(cwd) / "track01.cdda.wav").write_bytes(b"RIFF0001")
            (Path(cwd) / "track02.cdda.wav").write_bytes(b"RIFF0002")
            return subprocess.CompletedProcess(cmd, 0)
        if exe == "flac":
            out_idx = cmd.index("-o") + 1
            Path(cmd[out_idx]).write_bytes(b"fLaC")
            return subprocess.CompletedProcess(cmd, 0)
        raise AssertionError(f"Unexpected command: {cmd}")

    monkeypatch.setattr(audio_native.subprocess, "run", fake_run)

    tracks = [
        SimpleNamespace(track_number="1", basename="Opening", filename="", new_filename="", ripped=False, status=""),
        SimpleNamespace(track_number="2", basename="Finale", filename="", new_filename="", ripped=False, status=""),
    ]
    job = SimpleNamespace(
        job_id=42,
        disctype="music",
        devpath="/dev/disk4",
        artist="The Testers",
        album="Unit Album",
        title="The Testers - Unit Album",
        year="2024",
        poster_url="",
        tracks=tracks,
        config=SimpleNamespace(
            RAW_PATH=str(raw_dir),
            COMPLETED_PATH=str(completed_dir),
            LOGPATH=str(log_dir),
        ),
    )

    ok = audio_native.rip_audio_native(job, "audio.log")
    assert ok is True

    mock_platform.unmount_for_raw_access.assert_called_once_with("/dev/disk4", force=True)

    dest_dir = completed_dir / "music" / "The Testers" / "Unit Album"
    assert (dest_dir / "01 - Opening.flac").is_file()
    assert (dest_dir / "02 - Finale.flac").is_file()
    assert len(tagged_calls) == 2
    assert tagged_calls[0][1]["track_title"] == "Opening"
    assert tagged_calls[0][1]["artist"] == "The Testers"
    assert tagged_calls[0][1]["album"] == "Unit Album"
    assert tracks[0].ripped is True
    assert tracks[1].ripped is True


@pytest.mark.parametrize(
    ("audio_format", "expected_exe", "expected_ext"),
    [
        ("mp3", "lame", ".mp3"),
        ("alac", "ffmpeg", ".m4a"),
        ("aac", "ffmpeg", ".m4a"),
    ],
)
def test_rip_audio_native_encoder_formats(tmp_path, monkeypatch, audio_format, expected_exe, expected_ext):
    from arm.ripper import audio_native
    from arm.config import config as cfg

    raw_dir = tmp_path / "raw"
    completed_dir = tmp_path / "completed"
    log_dir = tmp_path / "logs"
    raw_dir.mkdir(exist_ok=True)
    completed_dir.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)

    monkeypatch.setitem(cfg.arm_config, "AUDIO_FORMAT", audio_format)
    monkeypatch.setitem(cfg.arm_config, "RAW_PATH", str(raw_dir))
    monkeypatch.setitem(cfg.arm_config, "COMPLETED_PATH", str(completed_dir))

    monkeypatch.setattr(audio_native, "get_platform", lambda: MagicMock())
    monkeypatch.setattr(audio_native, "database_updater", lambda args, job: None)
    monkeypatch.setattr(audio_native, "tag_audio_file", lambda *a, **kw: None)

    seen_cmds = []

    def fake_run(cmd, cwd=None, **kwargs):
        seen_cmds.append(cmd)
        if cmd[0] == "cd-paranoia":
            (Path(cwd) / "track01.cdda.wav").write_bytes(b"RIFF")
            return subprocess.CompletedProcess(cmd, 0)
        Path(cmd[-1]).write_bytes(b"ENCODED")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(audio_native.subprocess, "run", fake_run)

    job = SimpleNamespace(
        job_id=7,
        disctype="music",
        devpath="/dev/disk4",
        title="Artist - Album",
        year="",
        poster_url="",
        tracks=[],
        config=SimpleNamespace(
            RAW_PATH=str(raw_dir),
            COMPLETED_PATH=str(completed_dir),
            LOGPATH=str(log_dir),
        ),
    )

    assert audio_native.rip_audio_native(job, "audio.log") is True
    assert any(cmd[0] == expected_exe for cmd in seen_cmds)
    out_file = completed_dir / "music" / "Artist" / "Album" / f"01 - Track 01{expected_ext}"
    assert out_file.is_file()


def test_rip_audio_native_returns_false_on_cdparanoia_failure(tmp_path, monkeypatch):
    from arm.ripper import audio_native
    from arm.config import config as cfg

    raw_dir = tmp_path / "raw"
    completed_dir = tmp_path / "completed"
    log_dir = tmp_path / "logs"
    raw_dir.mkdir(exist_ok=True)
    completed_dir.mkdir(exist_ok=True)
    log_dir.mkdir(exist_ok=True)

    monkeypatch.setitem(cfg.arm_config, "AUDIO_FORMAT", "flac")
    monkeypatch.setattr(audio_native, "get_platform", lambda: MagicMock())
    db_updates = []
    monkeypatch.setattr(audio_native, "database_updater", lambda args, job: db_updates.append(args))
    monkeypatch.setattr(
        audio_native.subprocess,
        "run",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 1),
    )

    job = SimpleNamespace(
        job_id=9,
        disctype="music",
        devpath="/dev/disk4",
        title="",
        year="",
        poster_url="",
        tracks=[],
        config=SimpleNamespace(
            RAW_PATH=str(raw_dir),
            COMPLETED_PATH=str(completed_dir),
            LOGPATH=str(log_dir),
        ),
    )

    assert audio_native.rip_audio_native(job, "audio.log") is False
    assert any(u.get("status") == "fail" for u in db_updates)


def test_rip_music_routes_by_platform_and_config(monkeypatch):
    from arm.ripper import utils
    from arm.ripper import audio_native
    from arm.config import config as cfg

    job = SimpleNamespace(
        disctype="music",
        devpath="/dev/disk4",
        config=SimpleNamespace(LOGPATH="/tmp"),
    )

    native_mock = MagicMock(return_value=True)
    monkeypatch.setattr(audio_native, "rip_audio_native", native_mock)
    monkeypatch.setitem(cfg.arm_config, "AUDIO_RIPPER", "auto")
    monkeypatch.setattr(utils.sys, "platform", "darwin")

    assert utils.rip_music(job, "music.log") is True
    native_mock.assert_called_once_with(job, "music.log")

    # On Linux with "auto", rip_music should use abcde rather than native
    native_mock.reset_mock()
    monkeypatch.setattr(utils.sys, "platform", "linux")
    monkeypatch.setattr(utils, "database_updater", lambda args, job: None)
    monkeypatch.setattr(utils.subprocess, "check_output", lambda *a, **kw: b"Finished.")
    assert utils.rip_music(job, "music.log") is True
    native_mock.assert_not_called()


def test_tag_audio_file_flac_with_and_without_cover(tmp_path, monkeypatch):
    from arm.ripper import audio_native

    class FakeFlac(dict):
        def __init__(self, path):
            super().__init__()
            self.path = path
            self.pictures = []
            self.saved = False

        def add_picture(self, pic):
            self.pictures.append(pic)

        def save(self):
            self.saved = True

    instances = []

    def make_flac(path):
        obj = FakeFlac(path)
        instances.append(obj)
        return obj

    monkeypatch.setattr(audio_native, "FLAC", make_flac)

    f_with_art = tmp_path / "01.flac"
    audio_native.tag_audio_file(
        f_with_art,
        audio_format="flac",
        track_title="Track One",
        artist="Artist A",
        album="Album B",
        track_number=1,
        total_tracks=10,
        year="2024",
        cover_art=(b"\x89PNGdata", "image/png"),
    )
    flac_obj = instances[0]
    assert flac_obj["TITLE"] == "Track One"
    assert flac_obj["ARTIST"] == "Artist A"
    assert flac_obj["ALBUM"] == "Album B"
    assert flac_obj["TRACKNUMBER"] == "1"
    assert flac_obj["TRACKTOTAL"] == "10"
    assert flac_obj["DATE"] == "2024"
    assert len(flac_obj.pictures) == 1
    assert flac_obj.pictures[0].mime == "image/png"
    assert flac_obj.pictures[0].data == b"\x89PNGdata"
    assert flac_obj.saved is True

    f_no_art = tmp_path / "02.flac"
    audio_native.tag_audio_file(
        f_no_art,
        audio_format="flac",
        track_title="Track Two",
        artist="Artist A",
        album="Album B",
        track_number=2,
        total_tracks=10,
        year="",
        cover_art=None,
    )
    assert len(instances[1].pictures) == 0
    assert "DATE" not in instances[1]
    assert instances[1].saved is True


def test_tag_audio_file_mp3_with_and_without_cover(tmp_path, monkeypatch):
    from arm.ripper import audio_native

    class FakeTags(dict):
        def add(self, frame):
            self[frame.FrameID] = frame

    class FakeMP3:
        def __init__(self, path, ID3=None):
            self.path = path
            self.tags = None
            self.saved = False

        def add_tags(self):
            self.tags = FakeTags()

        def save(self):
            self.saved = True

    instances = []

    def make_mp3(path, ID3=None):
        obj = FakeMP3(path, ID3=ID3)
        instances.append(obj)
        return obj

    monkeypatch.setattr(audio_native, "MP3", make_mp3)

    audio_native.tag_audio_file(
        tmp_path / "01.mp3",
        audio_format="mp3",
        track_title="Song",
        artist="Band",
        album="Record",
        track_number=3,
        total_tracks=12,
        year="1999",
        cover_art=(b"\xff\xd8\xffJPEG", "image/jpeg"),
    )
    mp3_obj = instances[0]
    assert mp3_obj.tags["TIT2"].text == ["Song"]
    assert mp3_obj.tags["TPE1"].text == ["Band"]
    assert mp3_obj.tags["TALB"].text == ["Record"]
    assert mp3_obj.tags["TRCK"].text == ["3/12"]
    assert [str(t) for t in mp3_obj.tags["TDRC"].text] == ["1999"]
    assert mp3_obj.tags["APIC"].mime == "image/jpeg"
    assert mp3_obj.tags["APIC"].data == b"\xff\xd8\xffJPEG"
    assert mp3_obj.saved is True

    audio_native.tag_audio_file(
        tmp_path / "02.mp3",
        audio_format="mp3",
        track_title="Song 2",
        artist="Band",
        album="Record",
        track_number=4,
        total_tracks=12,
        cover_art=None,
    )
    assert "APIC" not in instances[1].tags
    assert "TDRC" not in instances[1].tags
    assert instances[1].saved is True


@pytest.mark.parametrize(
    ("audio_format", "cover_art", "expected_fmt"),
    [
        ("alac", (b"\x89PNGdata", "image/png"), "png"),
        ("aac", (b"\xff\xd8\xffJPEG", "image/jpeg"), "jpeg"),
        ("aac", None, None),
    ],
)
def test_tag_audio_file_mp4_formats(tmp_path, monkeypatch, audio_format, cover_art, expected_fmt):
    from mutagen.mp4 import MP4Cover
    from arm.ripper import audio_native

    class FakeMP4(dict):
        def __init__(self, path):
            super().__init__()
            self.path = path
            self.saved = False

        def save(self):
            self.saved = True

    instances = []

    def make_mp4(path):
        obj = FakeMP4(path)
        instances.append(obj)
        return obj

    monkeypatch.setattr(audio_native, "MP4", make_mp4)

    audio_native.tag_audio_file(
        tmp_path / "01.m4a",
        audio_format=audio_format,
        track_title="M4A Track",
        artist="M4A Artist",
        album="M4A Album",
        track_number=1,
        total_tracks=8,
        year="2025",
        cover_art=cover_art,
    )
    mp4_obj = instances[0]
    assert mp4_obj["\xa9nam"] == ["M4A Track"]
    assert mp4_obj["\xa9ART"] == ["M4A Artist"]
    assert mp4_obj["\xa9alb"] == ["M4A Album"]
    assert mp4_obj["trkn"] == [(1, 8)]
    assert mp4_obj["\xa9day"] == ["2025"]
    assert mp4_obj.saved is True
    if expected_fmt == "png":
        assert mp4_obj["covr"][0].imageformat == MP4Cover.FORMAT_PNG
    elif expected_fmt == "jpeg":
        assert mp4_obj["covr"][0].imageformat == MP4Cover.FORMAT_JPEG
    else:
        assert "covr" not in mp4_obj


def test_extract_metadata_prefers_track_filename_and_preserves_title():
    from arm.ripper.audio_native import _extract_metadata

    job = SimpleNamespace(
        title="Artist Album",
        tracks=[SimpleNamespace(track_number="1", filename="My Song", basename="My Album")],
    )
    artist, album, year, track_titles = _extract_metadata(job)
    assert artist == ""
    assert album == "Artist Album"
    assert year == ""
    assert track_titles == {1: "My Song"}

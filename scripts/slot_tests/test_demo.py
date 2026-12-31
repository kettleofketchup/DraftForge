import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

import scripts.demo as demo


class FakePlaywright:
    def __init__(self, returncode: int) -> None:
        self.returncode = returncode
        self.argvs: list[list[str]] = []

    def __call__(
        self, argv: Sequence[str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        self.argvs.append(list(argv))
        return subprocess.CompletedProcess(list(argv), self.returncode)


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    log: list[str] = []
    monkeypatch.setattr(demo, "flush_test_redis", lambda: None)
    monkeypatch.setattr(demo, "playwright_env", lambda: {})
    monkeypatch.setattr(demo, "reset_demo_data", lambda key: log.append(f"reset:{key}"))
    monkeypatch.setattr(demo, "copy_demo_videos", lambda: log.append("copy_videos"))
    monkeypatch.setattr(
        demo, "copy_demo_snapshots", lambda: log.append("copy_snapshots")
    )
    monkeypatch.setattr(demo, "DEMO_RESULTS", tmp_path / "demo-results")
    return log


def _playwright(monkeypatch: pytest.MonkeyPatch, returncode: int) -> FakePlaywright:
    fake = FakePlaywright(returncode)
    monkeypatch.setattr(demo.subprocess, "run", fake)
    return fake


@pytest.mark.parametrize(
    "argv",
    [
        ["shuffle"],
        ["snake"],
        ["herodraft"],
        ["csv"],
        ["event-creation"],
        ["roll-call"],
        ["season-organizer"],
        ["season-captains"],
        ["seasons"],
        ["create"],
        ["create", "--spec", "snake"],
        ["all"],
        ["snapshots"],
    ],
)
def test_failed_demo_exits_nonzero(
    monkeypatch: pytest.MonkeyPatch, calls: list[str], argv: list[str]
) -> None:
    _playwright(monkeypatch, 1)
    assert demo.main(argv) != 0


@pytest.mark.parametrize(
    "argv",
    [["shuffle"], ["roll-call"], ["create"], ["all"], ["snapshots"]],
)
def test_successful_demo_exits_zero(
    monkeypatch: pytest.MonkeyPatch, calls: list[str], argv: list[str]
) -> None:
    _playwright(monkeypatch, 0)
    assert demo.main(argv) == 0


def test_failed_demo_still_copies_partial_videos(
    monkeypatch: pytest.MonkeyPatch, calls: list[str]
) -> None:
    _playwright(monkeypatch, 1)
    assert demo.main(["roll-call"]) == 1
    assert calls[-1] == "copy_videos"


def test_failed_demo_reports_failure(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    _playwright(monkeypatch, 1)
    demo.main(["shuffle"])
    assert "playwright exited 1" in capsys.readouterr().err


def test_record_all_runs_every_demo_in_one_pass(
    monkeypatch: pytest.MonkeyPatch, calls: list[str]
) -> None:
    fake = _playwright(monkeypatch, 1)
    assert demo.main(["all"]) != 0
    assert len(fake.argvs) == 1
    assert "--grep" not in fake.argvs[0]
    assert calls[-1] == "copy_videos"


def test_quick_keeps_post_processing_after_failed_recording(
    monkeypatch: pytest.MonkeyPatch, calls: list[str]
) -> None:
    _playwright(monkeypatch, 1)
    monkeypatch.setattr(demo, "trim", lambda: calls.append("trim") or 0)
    monkeypatch.setattr(demo, "gifs", lambda **_: calls.append("gifs") or 0)
    monkeypatch.setattr(demo, "clips", lambda: calls.append("clips") or 0)
    assert demo.main(["quick"]) != 0
    assert calls[-3:] == ["trim", "gifs", "clips"]


@pytest.mark.parametrize(
    ("trimmed", "converted", "clipped", "expected"),
    [(0, 0, 0, 0), (1, 0, 0, 1), (0, 1, 0, 1), (0, 0, 1, 1)],
)
def test_quick_after_successful_recording(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[str],
    trimmed: int,
    converted: int,
    clipped: int,
    expected: int,
) -> None:
    _playwright(monkeypatch, 0)
    monkeypatch.setattr(demo, "trim", lambda: trimmed)
    monkeypatch.setattr(demo, "gifs", lambda **_: converted)
    monkeypatch.setattr(demo, "clips", lambda: clipped)
    assert demo.main(["quick"]) == expected


@pytest.mark.parametrize(
    ("key", "grep"),
    [
        ("season-organizer", "season organizer demo"),
        ("season-captains", "season captains demo"),
        ("seasons", "season (organizer|captains) demo"),
    ],
)
def test_season_demos_grep_their_specs(
    monkeypatch: pytest.MonkeyPatch, calls: list[str], key: str, grep: str
) -> None:
    fake = _playwright(monkeypatch, 0)
    assert demo.main([key]) == 0
    argv = fake.argvs[0]
    assert argv[argv.index("--grep") + 1] == grep
    assert not [c for c in calls if c.startswith("reset:")]
    assert calls[-1] == "copy_videos"


class FakeFfmpeg:
    def __init__(self) -> None:
        self.argvs: list[list[str]] = []

    def __call__(
        self, argv: Sequence[str], **_: object
    ) -> subprocess.CompletedProcess[str]:
        self.argvs.append(list(argv))
        Path(argv[-1]).write_bytes(b"trimmed")
        return subprocess.CompletedProcess(list(argv), 0, "", "")


@pytest.fixture
def trim_videos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeFfmpeg:
    videos = tmp_path / "assets" / "videos"
    videos.mkdir(parents=True)
    for name in ("season_organizer.webm", "snake_draft.webm"):
        (videos / name).write_bytes(b"webm")
    monkeypatch.setattr(demo, "DOCS_ASSETS", tmp_path / "assets")
    monkeypatch.setattr(
        demo, "load_trim_metadata", lambda: {"season_organizer.webm": 1.5}
    )
    monkeypatch.setattr(demo, "video_duration", lambda _: 30.0)
    monkeypatch.setattr(demo.shutil, "which", lambda _: "/usr/bin/ffmpeg")
    fake = FakeFfmpeg()
    monkeypatch.setattr(demo.subprocess, "run", fake)
    return fake


def _ffmpeg_input(argv: list[str]) -> str:
    return Path(argv[argv.index("-i") + 1]).name


def test_trim_metadata_only_skips_videos_without_metadata(
    trim_videos: FakeFfmpeg, capsys: pytest.CaptureFixture[str]
) -> None:
    assert demo.main(["trim", "--metadata-only"]) == 0
    [argv] = trim_videos.argvs
    assert _ffmpeg_input(argv) == "season_organizer.webm"
    assert argv[argv.index("-ss") + 1] == "1.5"
    assert "SKIPPED: snake_draft.webm (no trim metadata)" in capsys.readouterr().out


def test_trim_default_still_trims_everything(trim_videos: FakeFfmpeg) -> None:
    assert demo.main(["trim"]) == 0
    by_input = {_ffmpeg_input(a): a for a in trim_videos.argvs}
    assert set(by_input) == {"season_organizer.webm", "snake_draft.webm"}
    snake = by_input["snake_draft.webm"]
    assert snake[snake.index("-ss") + 1] == "3.0"


def test_trim_reencodes_so_the_cut_lands_between_keyframes(
    trim_videos: FakeFfmpeg,
) -> None:
    assert demo.main(["trim", "--metadata-only"]) == 0
    [argv] = trim_videos.argvs
    assert "copy" not in argv
    assert argv[argv.index("-c:v") + 1] == "libvpx-vp9"


def test_season_organizer_gif_starts_on_the_confirm_act() -> None:
    assert demo.GIF_START_OVERRIDES["season_organizer.webm"] == 115

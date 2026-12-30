"""Run the real just recipes with a recording python and npx.

DF_JUST_PYTHON points the recipes at a stub that records its cwd, a few env
vars and argv, so these check what each recipe hands to the slot helper,
manage.py and Playwright, including shell quoting, without containers.
"""

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
JUST = shutil.which("just")
SLOTS = ["-m", "scripts.slots", "--root", str(ROOT), "compose"]
STACK_IMAGES = ["-m", "scripts.stack_images"]
MIGRATE_TEST_DB = ["manage.py", "migrate", "--noinput"]
UP_TAIL = {
    "test::upd": ["up", "-d", "--remove-orphans"],
    "test::up": ["up", "--remove-orphans"],
}
APPS = [
    "steam",
    "app",
    "bracket",
    "discordbot",
    "events",
    "org",
    "user",
    "lobby",
    "opsnotices",
    "notifications",
    "league",
    "draft",
    "tournament",
    "surveys",
    "seasons",
]

pytestmark = pytest.mark.skipif(JUST is None, reason="just is not on PATH")

# Recipes run docker in parallel: the lock keeps each record and its separator together.
RECORDER = """#!/usr/bin/env bash
{{
    flock 9
    printf '%s\\0' "$PWD" "${{DISABLE_CACHE-}}" "${{TEST-}}" "${{DF_BASE_URL-}}" "${{DOTA_LOBBY_SIMULATOR_REQUIRED-}}" "${{DF_PW_RUN_DIR-}}" "$(basename "$0")" "$@" >&9
    printf '\\036' >&9
}} 9>> {log}
if [[ "${{1-}} ${{2-}} ${{3-}}" == "-m scripts.compose env" ]]; then
    echo "export DF_BASE_URL='https://localhost:13443'"
    echo "export DF_BASE_URL_SOURCE=runner"
fi
if [[ " $* " == *" compose --stack dev ps backend "* ]]; then
    # The backend reports running from the (DF_FAKE_PS_FAILS+1)th ps on.
    n=$(( $(cat "{log}.ps" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "{log}.ps"
    (( n > ${{DF_FAKE_PS_FAILS:-0}} )) && echo '[{{"State":"running"}}]'
    exit 0
fi
if [[ " $* " == *" compose ps --status running --quiet dota-lobby "* ]]; then
    # This slot's simulated dota_lobby, running when DF_FAKE_SIM_RUNNING is set.
    [[ -n "${{DF_FAKE_SIM_RUNNING-}}" ]] && echo 0123abcd
    exit 0
fi
if [[ " $* " == *" compose ps --services --status running backend celery-worker "* ]]; then
    [[ -n "${{DF_FAKE_DB_USERS_FAIL-}}" ]] && {{ echo "slot 3 belongs to another worktree" >&2; exit 1; }}
    printf '%s\n' ${{DF_FAKE_DB_USERS-}}
    exit 0
fi
if [[ "${{1-}} ${{2-}}" == "-m scripts.slots" && " $* " == *" ensure "* && -n "${{DF_FAKE_ENSURE_FAIL-}}" ]]; then
    echo "all 12 slots are held" >&2
    exit 1
fi
if [[ "$(basename "$0")" == npx && " $* " == *" --list "* ]]; then
    # One test count per --list call, in order (default 1).
    n=$(( $(cat "{log}.list" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "{log}.list"
    read -ra counts <<< "${{DF_FAKE_NPX_LISTS-}}"
    echo "Total: ${{counts[n-1]:-1}} tests in 1 file"
    exit 0
fi
if [[ "$(basename "$0")" == npx && -n "${{DF_FAKE_NPX_EXITS-}}" ]]; then
    # One exit code per npx call, in order.
    n=$(( $(cat "{log}.npx" 2>/dev/null || echo 0) + 1 ))
    echo "$n" > "{log}.npx"
    read -ra codes <<< "${{DF_FAKE_NPX_EXITS}}"
    exit "${{codes[n-1]:-0}}"
fi
exit "${{DF_FAKE_EXIT:-0}}"
"""


@dataclass(frozen=True)
class Call:
    cwd: Path
    disable_cache: str
    test: str
    base_url: str
    sim_required: str
    run_dir: str
    tool: str
    argv: list[str]


@dataclass
class Runner:
    log: Path
    env: dict[str, str]

    def __call__(
        self, *args: str, exit_code: int = 0, **extra_env: str
    ) -> subprocess.CompletedProcess[str]:
        assert JUST is not None
        self.log.write_bytes(b"")
        Path(f"{self.log}.ps").unlink(missing_ok=True)
        Path(f"{self.log}.npx").unlink(missing_ok=True)
        Path(f"{self.log}.list").unlink(missing_ok=True)
        env = {**self.env, "DF_FAKE_EXIT": str(exit_code), **extra_env}
        return subprocess.run(
            [JUST, "--justfile", str(ROOT / "justfile"), *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )

    def calls(self) -> list[Call]:
        """Every recorded call except the stack-image checks (see image_checks)."""
        return [c for c in self.all_calls() if c.argv[:2] != STACK_IMAGES]

    def image_checks(self) -> list[Call]:
        return [c for c in self.all_calls() if c.argv[:2] == STACK_IMAGES]

    def all_calls(self) -> list[Call]:
        out = []
        for record in self.log.read_bytes().split(b"\x1e"):
            if not record:
                continue
            cwd, cache, test, url, sim, run_dir, tool, *argv = record.decode().split(
                "\0"
            )[:-1]
            out.append(Call(Path(cwd), cache, test, url, sim, run_dir, tool, argv))
        return out

    def dry_run(self, *args: str) -> str:
        assert JUST is not None
        result = subprocess.run(
            [
                JUST,
                "--justfile",
                str(ROOT / "justfile"),
                "--dry-run",
                "--no-deps",
                *args,
            ],
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        return result.stderr


@pytest.fixture
def run(tmp_path: Path) -> Runner:
    log = tmp_path / "calls"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("python", "npx"):
        stub = bin_dir / name
        stub.write_text(RECORDER.format(log=str(log)))
        stub.chmod(0o755)
    # A present test DB keeps test::up/upd's ensure-db off docker and populate.
    test_db = tmp_path / "test.db.sqlite3"
    test_db.write_bytes(b"x")
    db_dir = tmp_path / "dbs"
    db_dir.mkdir()
    env = {
        **os.environ,
        "DF_JUST_PYTHON": str(bin_dir / "python"),
        "DF_TEST_DB_FILE": str(test_db),
        "DF_DB_DIR": str(db_dir),
        "DF_SLOT_FILE": str(tmp_path / "env.slot"),
        "DF_BACKEND_ENV_FILE": str(tmp_path / "backend.env"),
        "DF_PW_RESULTS_DIR": str(tmp_path / "test-results"),
        "DF_TEST_LIMITS": "0",
        # Keep container-access.sh off the real engine and setfacl.
        "DF_CONTAINER_HOST_UID": "",
        "DF_MEDIA_DIR": str(tmp_path / "media"),
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
    }
    for key in (
        "TEST",
        "DISABLE_CACHE",
        "DF_BASE_URL",
        "DOTA_LOBBY_SIMULATOR_REQUIRED",
        "DF_PW_CONTAINER",
        "DF_PW_IMAGE",
        "DF_PW_RUN_DIR",
        "DF_PW_KEEP_RUNS",
        "CI",
        "GITHUB_ACTIONS",
        "DJANGO_TEST_PROCESSES",
    ):
        env.pop(key, None)
    return Runner(log, env)


SHELL_CMDS = [
    "python manage.py test x -v 2",
    "python manage.py test x 2>&1 | tee /tmp/out && echo $HOME",
    "echo 'unbalanced",
]


@pytest.mark.parametrize("cmd", SHELL_CMDS)
def test_test_run_keeps_shell_semantics(run: Runner, cmd: str) -> None:
    result = run("test::run", cmd)
    assert result.returncode == 0, result.stderr
    [call] = run.calls()
    assert call.cwd == ROOT
    assert call.argv == [
        *SLOTS,
        "run",
        "--rm",
        "--entrypoint",
        "",
        "-e",
        "DJANGO_TEST_PROCESSES=6",
        "backend",
        "sh",
        "-c",
        cmd,
    ]


def test_test_run_empty_cmd_uses_image_default(run: Runner) -> None:
    assert run("test::run", "").returncode == 0
    [call] = run.calls()
    assert call.argv == [
        *SLOTS,
        *("run", "--rm", "--entrypoint", ""),
        *("-e", "DJANGO_TEST_PROCESSES=6", "backend"),
    ]


def test_test_run_respects_django_test_processes(run: Runner) -> None:
    run.env["DJANGO_TEST_PROCESSES"] = "2"
    assert run("test::run", "true").returncode == 0
    [call] = run.calls()
    assert "DJANGO_TEST_PROCESSES=2" in call.argv


def test_test_run_leaves_django_test_processes_alone_in_ci(run: Runner) -> None:
    run.env["CI"] = "true"
    assert run("test::run", "true").returncode == 0
    [call] = run.calls()
    assert not any("DJANGO_TEST_PROCESSES" in a for a in call.argv)


def _backend_all_execs(run: Runner) -> list[list[str]]:
    assert run("test::backend::all").returncode == 0
    return [c.argv for c in run.calls() if c.argv[: len(SLOTS) + 1] == [*SLOTS, "run"]]


def test_backend_all_runs_off_the_slot_stack_redis(run: Runner) -> None:
    # test::pw::run FLUSHALLs the slot stack's Redis, wiping a suite exec'd there.
    assert run("test::backend::all").returncode == 0
    calls = run.calls()
    composed = [c.argv[len(SLOTS) :] for c in calls if c.argv[: len(SLOTS)] == SLOTS]
    assert composed
    assert all(argv[0] == "run" for argv in composed), composed
    for argv in composed:
        at = argv.index("backend")
        assert argv[:4] == ["run", "--rm", "-T", "--entrypoint"]
        assert argv[at + 1 : at + 3] == ["python", "manage.py"]


def test_backend_all_caps_django_test_processes(run: Runner) -> None:
    execs = _backend_all_execs(run)
    assert execs
    for argv in execs:
        at = argv.index("backend")
        assert argv[at - 2 : at] == ["-e", "DJANGO_TEST_PROCESSES=6"]


def test_backend_all_respects_django_test_processes(run: Runner) -> None:
    run.env["DJANGO_TEST_PROCESSES"] = "2"
    assert all("DJANGO_TEST_PROCESSES=2" in a for a in _backend_all_execs(run))


def test_backend_all_leaves_django_test_processes_alone_in_ci(run: Runner) -> None:
    run.env["CI"] = "true"
    execs = _backend_all_execs(run)
    assert execs
    assert not any("DJANGO_TEST_PROCESSES" in a for argv in execs for a in argv)


def test_test_run_other_service(run: Runner) -> None:
    assert run("test::run", "ls", "frontend").returncode == 0
    [call] = run.calls()
    assert call.argv[-4:] == ["frontend", "sh", "-c", "ls"]


@pytest.mark.parametrize(
    ("recipe", "args"),
    [
        ("test::upd", ()),
        ("test::up", ()),
        ("test::run", ("true",)),
        ("dev::upd", ()),
        ("dev::up", ("--no-sync",)),
        ("dev::debug", ()),
    ],
)
def test_stack_starts_pull_missing_hash_images_first(
    run: Runner, recipe: str, args: tuple[str, ...]
) -> None:
    assert run(recipe, *args).returncode == 0
    calls = run.all_calls()
    checks = [i for i, c in enumerate(calls) if c.argv[:2] == STACK_IMAGES]
    composes = [i for i, c in enumerate(calls) if c.argv[:4] == SLOTS[:4]]
    assert [calls[i].argv for i in checks] == [[*STACK_IMAGES, "missing"]]
    assert calls[checks[0]].cwd == ROOT
    assert composes and checks[0] < composes[-1]


def test_stack_pull_pulls_by_hash_then_the_rest(run: Runner, tmp_path: Path) -> None:
    _docker_stub(tmp_path)
    assert run("test::pull").returncode == 0
    tools = [(c.tool, c.argv) for c in run.all_calls()]
    hash_checks = [a for t, a in tools if t == "docker" and a[:1] == ["pull"]]
    assert len(hash_checks) >= 3
    assert tools[-1] == ("python", [*SLOTS, "pull", "--ignore-pull-failures"])


def test_test_run_failure_exits_nonzero(run: Runner) -> None:
    assert run("test::run", "false", exit_code=3).returncode == 3


@pytest.mark.parametrize("cmd", SHELL_CMDS)
def test_dev_run_keeps_shell_semantics(run: Runner, cmd: str) -> None:
    assert run("dev::run", cmd).returncode == 0
    [call] = run.calls()
    assert call.argv == [
        *SLOTS,
        "--stack",
        "dev",
        "run",
        "--rm",
        "backend",
        "sh",
        "-c",
        cmd,
    ]


@pytest.mark.parametrize(
    "recipe,stack",
    [
        ("test::exec", []),
        ("dev::exec", ["--stack", "dev"]),
        ("prod::exec", ["--stack", "prod"]),
    ],
)
@pytest.mark.parametrize(
    "cmd", ["python manage.py shell", "cat a > b && echo $X | wc", "echo 'unbalanced"]
)
def test_exec_keeps_shell_semantics(
    run: Runner, recipe: str, stack: list[str], cmd: str
) -> None:
    assert run(recipe, "backend", cmd).returncode == 0
    [call] = run.calls()
    assert call.argv == [*SLOTS, *stack, "exec", "backend", "sh", "-c", cmd]


@pytest.mark.parametrize(
    "recipe,tail",
    [
        ("test::down", ["down", "--remove-orphans"]),
        ("test::upd", ["up", "-d", "--remove-orphans"]),
        ("test::stop", ["stop"]),
        ("test::logs", ["logs", "-f"]),
        ("dev::down", ["--stack", "dev", "down", "--remove-orphans"]),
        ("dev::stop", ["--stack", "dev", "stop"]),
        ("prod::down", ["--stack", "prod", "down", "--remove-orphans"]),
        ("dev::up", ["--stack", "dev", "up", "--remove-orphans"]),
    ],
)
def test_stack_verbs_go_through_the_slot_helper(
    run: Runner, recipe: str, tail: list[str]
) -> None:
    args = ["--no-sync"] if recipe == "dev::up" else []
    assert run(recipe, *args).returncode == 0, recipe
    [call] = [c for c in run.calls() if c.argv != MIGRATE_TEST_DB]
    assert call.argv == [*SLOTS, *tail]


@pytest.mark.parametrize("recipe", ["test::upd", "test::up"])
def test_stack_start_migrates_an_existing_test_db_first(
    run: Runner, recipe: str
) -> None:
    assert run(recipe).returncode == 0
    calls = run.calls()
    argvs = [c.argv for c in calls]
    migrate = argvs.index(MIGRATE_TEST_DB)
    assert calls[migrate].test == "true"
    assert migrate < argvs.index([*SLOTS, *UP_TAIL[recipe]])


@pytest.mark.parametrize(
    "action,tail",
    [
        # The whole stack with the profile on: slots N >= 1 scale services
        # that `up dota-lobby` would leave out of the selection.
        ("up", ["up", "-d"]),
        ("down", ["rm", "--stop", "--force", "dota-lobby"]),
        ("restart", ["restart", "dota-lobby"]),
        ("logs", ["logs", "-f", "dota-lobby"]),
        ("ps", ["ps", "dota-lobby"]),
    ],
)
def test_dota_lobby_simulator_recipe(run: Runner, action: str, tail: list[str]) -> None:
    assert run("test::dota-lobby", action).returncode == 0
    [call] = run.calls()
    assert call.argv == [*SLOTS, *tail]


def test_dota_lobby_simulator_recipe_rejects_unknown_actions(run: Runner) -> None:
    result = run("test::dota-lobby", "bogus")
    assert result.returncode == 2 and "usage" in result.stderr
    assert run.calls() == []


def test_test_compose_passes_args_verbatim(run: Runner) -> None:
    assert (
        run("test::compose", "--stack", "dev", "config", "--services").returncode == 0
    )
    [call] = run.calls()
    assert call.argv == [*SLOTS, "--stack", "dev", "config", "--services"]


def test_dev_up_rejects_unknown_options(run: Runner) -> None:
    result = run("dev::up", "--bogus")
    assert result.returncode == 2 and "--no-sync" in result.stderr
    assert run.calls() == []


@pytest.mark.parametrize("stack,expected", [(None, "dev"), ("test", "test")])
def test_discord_logs_follows_the_stack(
    run: Runner, stack: str | None, expected: str
) -> None:
    assert run("discord::logs", *([stack] if stack else [])).returncode == 0
    [call] = run.calls()
    assert call.argv == [
        *SLOTS,
        "--stack",
        expected,
        "logs",
        "-f",
        "--tail=100",
        "discord-bot",
    ]


def test_dev_debug_migrates_with_dev_env_then_starts_dev(run: Runner) -> None:
    assert run("dev::debug").returncode == 0
    calls = run.calls()
    manage = [c for c in calls if c.argv[:1] == ["manage.py"]]
    assert [c.argv for c in manage] == [
        ["manage.py", "makemigrations", *APPS],
        ["manage.py", "migrate"],
    ]
    assert all(
        c.cwd == ROOT / "backend" and c.test == "false" and c.disable_cache == "true"
        for c in manage
    )
    up = calls[-1]
    assert up.argv == [
        *SLOTS,
        "--stack",
        "dev",
        "--ansi",
        "always",
        "up",
        "--no-attach",
        "nginx",
        "--remove-orphans",
    ]
    assert up.test == "false"


DB_FILES = {"test.db.sqlite3", "dev.db.sqlite3", "data"}


def test_touch_dbs_creates_the_dbs_in_df_db_dir(run: Runner) -> None:
    before = {p.name for p in (ROOT / "backend").iterdir()}
    assert run("db::touch-dbs").returncode == 0
    db_dir = Path(run.env["DF_DB_DIR"])
    assert {p.name for p in db_dir.iterdir()} == DB_FILES
    assert [p.name for p in (db_dir / "data").iterdir()] == ["prod.db.sqlite3"]
    assert {p.name for p in (ROOT / "backend").iterdir()} == before


def test_release_refuses_while_the_db_is_outside_the_data_dir(run: Runner) -> None:
    db_dir = Path(run.env["DF_DB_DIR"])
    (db_dir / "prod.db.sqlite3").write_bytes(b"x")
    (db_dir / "data").mkdir()
    (db_dir / "data" / "prod.db.sqlite3").write_bytes(b"")
    result = run("dev::release")
    assert result.returncode == 1
    assert "data/prod.db.sqlite3" in result.stderr
    assert run.calls() == []


def test_migrate_all_uses_each_env(run: Runner) -> None:
    assert run("db::migrate::all").returncode == 0
    migrates = [c for c in run.calls() if c.argv == ["manage.py", "migrate"]]
    assert [c.test for c in migrates] == ["false", "false", "true"]


@pytest.mark.parametrize(
    "args,apps",
    [((), APPS), (("app", "events"), ["app", "events"])],
)
def test_makemigrations_app_list(
    run: Runner, args: tuple[str, ...], apps: list[str]
) -> None:
    assert run("db::makemigrations", *args).returncode == 0
    [call] = run.calls()
    assert call.argv == ["manage.py", "makemigrations", *apps]


def test_populate_users_migrates_test_then_passes_force(run: Runner) -> None:
    assert run("db::populate::users", "--force").returncode == 0
    calls = run.calls()
    assert calls[-1].argv == ["manage.py", "populate_users", "--force"]
    assert all(c.test == "true" and c.cwd == ROOT / "backend" for c in calls)


@pytest.mark.parametrize("flags,force", [((), "False"), (("--force",), "True")])
def test_populate_shell_helpers_pass_force(
    run: Runner, flags: tuple[str, ...], force: str
) -> None:
    assert run("db::populate::demo-tournaments", *flags).returncode == 0
    [call] = run.calls()
    code = (
        "from tests.populate import populate_demo_tournaments; "
        "from tests.populate.utils import without_task_publishing\n"
        f"with without_task_publishing(): populate_demo_tournaments(force={force})"
    )
    assert call.argv == ["manage.py", "shell", "-c", code]


def test_populate_rejects_unknown_flags(run: Runner) -> None:
    result = run("db::populate::steam-mock", "--forse")
    assert result.returncode == 2 and run.calls() == []


DB_USERS_PS = [
    *SLOTS,
    "ps",
    "--services",
    "--status",
    "running",
    "backend",
    "celery-worker",
]


def _sidecars(run: Runner) -> list[Path]:
    db = Path(run.env["DF_TEST_DB_FILE"])
    return [db.with_name(db.name + suffix) for suffix in ("-wal", "-shm")]


def _seed_sidecars(run: Runner) -> None:
    for sidecar in _sidecars(run):
        sidecar.write_bytes(b"stale")


def _claim_slot(run: Runner) -> None:
    Path(run.env["DF_SLOT_FILE"]).write_text("DF_SLOT=3\n")


def test_populate_fresh_replaces_the_db_and_its_wal_sidecars(run: Runner) -> None:
    _seed_sidecars(run)
    result = run("db::populate::fresh")
    assert result.returncode == 0, result.stderr
    db = Path(run.env["DF_TEST_DB_FILE"])
    assert db.exists() and db.read_bytes() == b""
    assert not any(p.exists() for p in _sidecars(run))
    calls = run.calls()
    assert not any(c.argv[: len(SLOTS)] == SLOTS for c in calls)
    assert calls[-1].argv == ["manage.py", "populate_all", "--force"]


def test_populate_fresh_stops_and_restarts_this_slots_db_users(run: Runner) -> None:
    _claim_slot(run)
    _seed_sidecars(run)
    result = run("db::populate::fresh", DF_FAKE_DB_USERS="backend celery-worker")
    assert result.returncode == 0, result.stderr
    argvs = [c.argv for c in run.calls()]
    order = [
        argvs.index(DB_USERS_PS),
        argvs.index([*SLOTS, "stop", "backend", "celery-worker"]),
        argvs.index(["manage.py", "migrate"]),
        argvs.index(["manage.py", "populate_all", "--force"]),
        argvs.index([*SLOTS, "start", "backend", "celery-worker"]),
    ]
    assert order == sorted(order)
    assert not any(p.exists() for p in _sidecars(run))


def test_populate_fresh_leaves_a_stopped_slot_alone(run: Runner) -> None:
    _claim_slot(run)
    assert run("db::populate::fresh").returncode == 0
    slot_calls = [c.argv for c in run.calls() if c.argv[: len(SLOTS)] == SLOTS]
    assert slot_calls == [DB_USERS_PS]


def test_populate_fresh_refuses_when_the_slot_check_fails(run: Runner) -> None:
    _claim_slot(run)
    _seed_sidecars(run)
    result = run("db::populate::fresh", DF_FAKE_DB_USERS_FAIL="1")
    assert result.returncode != 0
    assert "another worktree" in result.stderr
    assert Path(run.env["DF_TEST_DB_FILE"]).read_bytes() == b"x"
    assert all(p.exists() for p in _sidecars(run))
    assert [c.argv for c in run.calls()] == [DB_USERS_PS]


def test_reset_test_stops_db_users_and_drops_wal_sidecars(
    run: Runner, tmp_path: Path
) -> None:
    _docker_stub(tmp_path)
    _claim_slot(run)
    _seed_sidecars(run)
    result = run("db::reset-test", DF_FAKE_DB_USERS="backend")
    assert result.returncode == 0, result.stderr
    calls = run.calls()
    argvs = [c.argv for c in calls]
    cp = next(
        i for i, c in enumerate(calls) if c.tool == "docker" and c.argv[:1] == ["cp"]
    )
    assert calls[cp].argv[-1] == run.env["DF_TEST_DB_FILE"]
    order = [
        argvs.index([*SLOTS, "stop", "backend"]),
        cp,
        argvs.index([*SLOTS, "start", "backend"]),
    ]
    assert order == sorted(order)
    assert not any(p.exists() for p in _sidecars(run))


def _setfacl_stub(tmp_path: Path) -> Path:
    log = tmp_path / "setfacl-calls"
    stub = tmp_path / "bin" / "setfacl"
    stub.write_text(f'#!/usr/bin/env bash\nprintf "%s\\n" "$*" >> {log}\n')
    stub.chmod(0o755)
    return log


# The stubbed `docker cp` writes nothing, so reset-test only grants the directory.
@pytest.mark.parametrize(
    ("recipe", "stub_docker", "has_db"),
    [
        ("db::populate::fresh", False, True),
        ("db::reset-test", True, False),
        ("db::populate::all", True, False),
        ("test::upd", False, True),
    ],
)
def test_test_db_writers_grant_the_container_user(
    run: Runner, tmp_path: Path, recipe: str, stub_docker: bool, has_db: bool
) -> None:
    if stub_docker:
        _docker_stub(tmp_path)
    log = _setfacl_stub(tmp_path)
    result = run(recipe, DF_CONTAINER_HOST_UID="4242")
    assert result.returncode == 0, result.stderr
    db = run.env["DF_TEST_DB_FILE"]
    expected = [
        f"-m u:4242:rwx,d:u:4242:rwx,d:u:{os.getuid()}:rwx -- {Path(db).parent}"
    ]
    if has_db:
        expected.append(f"-m u:4242:rw-,m::rw- -- {db}")
    # populate::fresh also migrates, whose touch-dbs grants first.
    assert log.read_text().splitlines()[-len(expected) :] == expected


@pytest.mark.parametrize(
    "recipe", ["db::touch-dbs", "db::migrate::dev", "dev::debug", "dev::mac"]
)
def test_dev_db_writers_grant_the_container_user(
    run: Runner, tmp_path: Path, recipe: str
) -> None:
    log = _setfacl_stub(tmp_path)
    result = run(recipe, DF_CONTAINER_HOST_UID="4242")
    assert result.returncode == 0, result.stderr
    db_dir = Path(run.env["DF_DB_DIR"])
    assert log.read_text().splitlines() == [
        f"-m u:4242:rwx,d:u:4242:rwx,d:u:{os.getuid()}:rwx -- {db_dir}",
        f"-m u:4242:rw-,m::rw- -- {db_dir / 'test.db.sqlite3'} {db_dir / 'dev.db.sqlite3'}",
    ]


def test_dev_up_grants_the_dev_db_before_starting(run: Runner, tmp_path: Path) -> None:
    log = _setfacl_stub(tmp_path)
    db_dir = Path(run.env["DF_DB_DIR"])
    (db_dir / "dev.db.sqlite3").write_bytes(b"")
    result = run("dev::up", "--no-sync", DF_CONTAINER_HOST_UID="4242")
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [
        f"-m u:4242:rwx,d:u:4242:rwx,d:u:{os.getuid()}:rwx -- {db_dir}",
        f"-m u:4242:rw-,m::rw- -- {db_dir / 'dev.db.sqlite3'}",
    ]


@pytest.mark.parametrize(
    ("recipe", "args"),
    [
        ("test::upd", ()),
        ("test::up", ()),
        ("dev::debug", ()),
        ("dev::mac", ()),
        ("dev::up", ("--no-sync",)),
    ],
)
def test_stack_starts_grant_the_media_dir(
    run: Runner, tmp_path: Path, recipe: str, args: tuple[str, ...]
) -> None:
    media = Path(run.env["DF_MEDIA_DIR"])
    (media / "mmr_requests").mkdir(parents=True)
    (media / "mmr_requests" / "a.png").write_bytes(b"")
    log = _setfacl_stub(tmp_path)
    result = run(recipe, *args, DF_CONTAINER_HOST_UID="4242")
    assert result.returncode == 0, result.stderr
    calls = log.read_text().splitlines()
    assert f"-m u:4242:rwx -- {media} {media / 'mmr_requests'}" in calls
    assert f"-m u:4242:rw-,m::rw- -- {media / 'mmr_requests' / 'a.png'}" in calls


def _stat_stub(tmp_path: Path, owner: str) -> None:
    stub = tmp_path / "bin" / "stat"
    stub.write_text(f"#!/usr/bin/env bash\necho {owner}\n")
    stub.chmod(0o755)


CHOWN_ADVICE = "run sudo chown 1000:1000"


# dev::release stops at its (failing) image pull, after the media check.
@pytest.mark.parametrize(
    ("recipe", "exit_code"), [("prod::up", 0), ("dev::release", 1)]
)
def test_media_chown_advice_only_on_a_rootful_engine(
    run: Runner, tmp_path: Path, recipe: str, exit_code: int
) -> None:
    _stat_stub(tmp_path, "4321")
    log = _setfacl_stub(tmp_path)
    result = run(recipe, exit_code=exit_code)
    assert CHOWN_ADVICE in result.stderr
    assert not log.exists()
    assert Path(run.env["DF_MEDIA_DIR"]).is_dir()


@pytest.mark.parametrize(
    ("recipe", "exit_code"), [("prod::up", 0), ("dev::release", 1)]
)
def test_media_on_a_rootless_engine_gets_the_grant_not_the_advice(
    run: Runner, tmp_path: Path, recipe: str, exit_code: int
) -> None:
    _stat_stub(tmp_path, "4321")
    log = _setfacl_stub(tmp_path)
    result = run(recipe, exit_code=exit_code, DF_CONTAINER_HOST_UID="4242")
    assert CHOWN_ADVICE not in result.stderr
    assert f"-m u:4242:rwx -- {run.env['DF_MEDIA_DIR']}" in log.read_text().splitlines()


def test_test_populate_all_is_a_fresh_populate(run: Runner) -> None:
    text = run.dry_run("test::populate::all")
    assert "db::populate::fresh" in text


@pytest.mark.parametrize(
    "args,tail",
    [
        (
            ("version::set", "1.2.3", "--no-commit"),
            ["-m", "scripts.version", "set", "1.2.3", "--no-commit"],
        ),
        (("version::from-pyproject",), ["-m", "scripts.version", "from-pyproject"]),
        (
            ("demo::create", "shuffle"),
            ["-m", "scripts.demo", "create", "--spec", "shuffle"],
        ),
        (("demo::gifs", "--fps", "15"), ["-m", "scripts.demo", "gifs", "--fps", "15"]),
        (
            ("test::demo::trim", "--no-auto"),
            ["-m", "scripts.demo", "trim", "--no-auto"],
        ),
        (("demo::seasons",), ["-m", "scripts.demo", "seasons"]),
        (
            ("test::demo::season-captains",),
            ["-m", "scripts.demo", "season-captains"],
        ),
        (
            ("demo::trim", "--metadata-only"),
            ["-m", "scripts.demo", "trim", "--metadata-only"],
        ),
        *[
            (("test::reaper", v), ["-m", "scripts.slot_reaper", "--root", str(ROOT), v])
            for v in ("install", "uninstall", "status", "render")
        ],
    ],
)
def test_python_cli_recipes(
    run: Runner, args: tuple[str, ...], tail: list[str]
) -> None:
    assert run(*args).returncode == 0
    [call] = run.calls()
    assert call.cwd == ROOT and call.argv == tail


def test_reaper_recipe_dry_run(run: Runner) -> None:
    text = run.dry_run("test::reaper", "status").strip()
    assert text.startswith("cd ")
    assert "-m scripts.slot_reaper --root" in text


def test_playwright_runs_in_frontend_with_the_slot_url(run: Runner) -> None:
    result = run("test::pw::cicd-chromium", "--shard=1/4")
    assert result.returncode == 0, result.stderr
    env_call, flush_call, npx = run.calls()
    assert env_call.argv == ["-m", "scripts.compose", "env"]
    assert flush_call.argv == ["-m", "scripts.compose", "flush-redis"]
    assert npx.tool == "npx" and npx.cwd == ROOT / "frontend"
    assert npx.base_url == "https://localhost:13443"
    assert npx.argv == [
        "playwright",
        "test",
        "--grep",
        "@cicd",
        "--project=chromium",
        "--no-deps",
        "--shard=1/4",
    ]


PW_IMAGE = "ghcr.io/kettleofketchup/draftforge/playwright-runner:latest"


def _docker_stub(tmp_path: Path) -> None:
    stub = tmp_path / "bin" / "docker"
    stub.write_text(RECORDER.format(log=str(tmp_path / "calls")))
    stub.chmod(0o755)


def test_playwright_runs_in_the_runner_image(run: Runner, tmp_path: Path) -> None:
    _docker_stub(tmp_path)
    result = run("test::pw::cicd-chromium", "--shard=1/4", DF_PW_CONTAINER="1")
    assert result.returncode == 0, result.stderr
    env_call, flush_call, docker = run.calls()
    assert env_call.argv == ["-m", "scripts.compose", "env"]
    assert flush_call.argv == ["-m", "scripts.compose", "flush-redis"]
    frontend = str(ROOT / "frontend")
    assert docker.tool == "docker" and docker.cwd == ROOT / "frontend"
    assert docker.base_url == "https://localhost:13443"
    argv = docker.argv
    assert argv[:7] == [
        "run",
        "--rm",
        "--network",
        "host",
        "--ipc",
        "host",
        "--entrypoint",
    ]
    assert argv[argv.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
    passed = {argv[i + 1] for i, a in enumerate(argv) if a == "-e"}
    assert {
        "HOME=/tmp",
        "DF_BASE_URL",
        "DF_BASE_URL_SOURCE",
        "CI",
        "PLAYWRIGHT_WORKERS",
        "DOTA_LOBBY_SIMULATOR_REQUIRED",
    } <= passed
    assert argv[argv.index("-v") + 1] == f"{frontend}:{frontend}"
    assert argv[argv.index("-w") + 1] == frontend
    tail = argv[argv.index(PW_IMAGE) + 1 :]
    assert tail == [
        "node_modules/.bin/playwright",
        "test",
        "--grep",
        "@cicd",
        "--project=chromium",
        "--no-deps",
        "--shard=1/4",
    ]


def test_container_playwright_requires_a_running_simulator(
    run: Runner, tmp_path: Path
) -> None:
    _docker_stub(tmp_path)
    result = run(
        "test::pw::cicd-dota-lobby", DF_PW_CONTAINER="1", DF_FAKE_SIM_RUNNING="1"
    )
    assert result.returncode == 0, result.stderr
    docker = run.calls()[-1]
    assert docker.tool == "docker" and docker.sim_required == "1"
    assert "DOTA_LOBBY_SIMULATOR_REQUIRED" in docker.argv


def test_org_features_cicd_runs_only_its_project(run: Runner) -> None:
    assert run("test::pw::cicd-org-features", "--workers=1").returncode == 0
    npx = run.calls()[-1]
    assert npx.argv == [
        "playwright",
        "test",
        "--grep",
        "@cicd",
        "--project=org-features-sequential",
        "--no-deps",
        "--workers=1",
    ]


@pytest.mark.parametrize("recipe", ["test::pw::headless", "test::pw::cicd"])
def test_full_suites_include_org_features(run: Runner, recipe: str) -> None:
    assert run(recipe).returncode == 0
    assert "--project=org-features-sequential" in run.calls()[-1].argv


def test_seasons_cicd_runs_only_its_project(run: Runner) -> None:
    assert run("test::pw::cicd-seasons", "--workers=1").returncode == 0
    npx = run.calls()[-1]
    assert npx.argv == [
        "playwright",
        "test",
        "--grep",
        "@cicd",
        "--project=seasons-sequential",
        "--no-deps",
        "--workers=1",
    ]


@pytest.mark.parametrize("recipe", ["test::pw::headless", "test::pw::cicd"])
def test_full_suites_include_seasons(run: Runner, recipe: str) -> None:
    assert run(recipe).returncode == 0
    assert "--project=seasons-sequential" in run.calls()[-1].argv


SEQUENTIAL_PROJECTS = [
    "--project=herodraft",
    "--project=events-sequential",
    "--project=dota-lobby-sequential",
    "--project=org-features-sequential",
    "--project=seasons-sequential",
]


def _npx_argvs(run: Runner) -> list[list[str]]:
    return [c.argv for c in run.calls() if c.tool == "npx" and "--list" not in c.argv]


def _npx_lists(run: Runner) -> list[list[str]]:
    return [c.argv for c in run.calls() if c.tool == "npx" and "--list" in c.argv]


def test_headless_runs_chromium_then_the_sequential_projects(run: Runner) -> None:
    assert run("test::pw::headless", "--workers=2").returncode == 0
    list_head = ["playwright", "test", "--list", "--pass-with-no-tests"]
    assert _npx_lists(run) == [
        [*list_head, "--project=chromium", "--workers=2", "--reporter=list"],
        [
            *list_head,
            *SEQUENTIAL_PROJECTS,
            "--no-deps",
            "--workers=2",
            "--reporter=list",
        ],
    ]
    assert _npx_argvs(run) == [
        ["playwright", "test", "--project=chromium", "--workers=2"],
        ["playwright", "test", *SEQUENTIAL_PROJECTS, "--no-deps", "--workers=2"],
    ]


def test_headless_runs_the_sequential_projects_when_chromium_fails(
    run: Runner,
) -> None:
    result = run("test::pw::headless", DF_FAKE_NPX_EXITS="1 0")
    assert result.returncode == 1
    assert len(_npx_argvs(run)) == 2
    assert "chromium phase exit 1, sequential phase exit 0" in result.stderr


def test_headless_fails_when_only_the_sequential_projects_fail(run: Runner) -> None:
    assert run("test::pw::headless", DF_FAKE_NPX_EXITS="0 1").returncode == 1


def test_headless_stops_when_chromium_is_interrupted(run: Runner) -> None:
    result = run("test::pw::headless", DF_FAKE_NPX_EXITS="130")
    assert result.returncode == 130
    assert len(_npx_argvs(run)) == 1


@pytest.mark.parametrize(
    "lists,phase,skipped",
    [
        (
            "0 9",
            "--project=herodraft",
            "chromium phase skipped, sequential phase exit 0",
        ),
        (
            "9 0",
            "--project=chromium",
            "chromium phase exit 0, sequential phase skipped",
        ),
    ],
)
def test_headless_skips_a_phase_with_no_matching_tests(
    run: Runner, lists: str, phase: str, skipped: str
) -> None:
    result = run("test::pw::headless", "roll-call", DF_FAKE_NPX_LISTS=lists)
    assert result.returncode == 0, result.stderr
    runs = _npx_argvs(run)
    assert len(runs) == 1 and phase in runs[0]
    assert skipped in result.stderr


def test_headless_fails_when_no_phase_matches(run: Runner) -> None:
    result = run("test::pw::headless", "no-such-spec", DF_FAKE_NPX_LISTS="0 0")
    assert result.returncode == 1
    assert _npx_argvs(run) == []
    assert "no tests match: no-such-spec" in result.stderr


def test_headless_fails_when_the_only_phase_run_fails(run: Runner) -> None:
    result = run("test::pw::headless", DF_FAKE_NPX_LISTS="0 9", DF_FAKE_NPX_EXITS="1")
    assert result.returncode == 1
    assert "chromium phase skipped, sequential phase exit 1" in result.stderr


SIM_PS = [*SLOTS, "ps", "--status", "running", "--quiet", "dota-lobby"]
DOTA_LOBBY_PW = ["--project=dota-lobby-sequential", "--no-deps", "--workers=1"]


@pytest.mark.parametrize(
    "recipe,grep",
    [("test::pw::dota-lobby", []), ("test::pw::cicd-dota-lobby", ["--grep", "@cicd"])],
)
def test_dota_lobby_specs_skip_without_the_simulator(
    run: Runner, recipe: str, grep: list[str]
) -> None:
    assert run(recipe, "--workers=1").returncode == 0
    ps, *_, npx = run.calls()
    assert ps.argv == SIM_PS
    assert npx.tool == "npx" and npx.argv == [
        "playwright",
        "test",
        *grep,
        *DOTA_LOBBY_PW,
    ]
    assert npx.sim_required == ""


@pytest.mark.parametrize(
    "recipe", ["test::pw::dota-lobby", "test::pw::cicd-dota-lobby"]
)
def test_dota_lobby_specs_require_a_running_simulator(run: Runner, recipe: str) -> None:
    assert run(recipe, "--workers=1", DF_FAKE_SIM_RUNNING="1").returncode == 0
    npx = run.calls()[-1]
    assert npx.tool == "npx" and npx.sim_required == "1"


def test_dota_lobby_specs_keep_the_callers_choice(run: Runner) -> None:
    result = run(
        "test::pw::dota-lobby",
        DOTA_LOBBY_SIMULATOR_REQUIRED="0",
        DF_FAKE_SIM_RUNNING="1",
    )
    assert result.returncode == 0
    calls = run.calls()
    assert SIM_PS not in [c.argv for c in calls]
    assert calls[-1].tool == "npx" and calls[-1].sim_required == "0"


def test_playwright_grep_keeps_spaces(run: Runner) -> None:
    assert (
        run("test::pw::grep", "should complete a draft", "--workers=1").returncode == 0
    )
    npx = run.calls()[-1]
    assert npx.argv == [
        "playwright",
        "test",
        "--grep",
        "should complete a draft",
        "--no-deps",
        "--workers=1",
    ]


def test_playwright_stops_when_there_is_no_slot(run: Runner) -> None:
    result = run("test::pw::headless", exit_code=1)
    assert result.returncode != 0
    assert [c.tool for c in run.calls()] == ["python"]


def test_setup_allocates_before_any_compose_call() -> None:
    assert JUST is not None
    text = subprocess.run(
        [JUST, "--justfile", str(ROOT / "justfile"), "--dry-run", "test::setup"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    ensure = text.index("scripts.slots --root")
    assert "ensure" in text[ensure : text.index("\n", ensure)]
    assert ensure < text.index("compose down")
    assert "compose --ansi always up -d" in text


def test_release_pulls_then_stops_migrates_and_starts() -> None:
    assert JUST is not None
    text = subprocess.run(
        [JUST, "--justfile", str(ROOT / "justfile"), "--dry-run", "dev::release"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    order = [
        text.index("compose --stack release pull"),
        text.index("makemigrations --check --dry-run"),
        text.index("compose --stack release down"),
        text.index("db::migrate-env release"),
        text.index("db::baseline-team-states release --batch-size 100"),
        text.index("uncaptured=0"),
        text.index("compose --stack release up -d"),
    ]
    assert order == sorted(order)
    assert "docker::release::pull" not in text
    assert "in-env.sh' release" in text or "in-env.sh release" in text


def _index(calls: list[Call], pred: object) -> int:
    return next(i for i, c in enumerate(calls) if pred(c))  # type: ignore[operator]


def test_dev_up_waits_for_backend_then_syncs_links_and_follows_logs(
    run: Runner,
) -> None:
    result = run("dev::up", DF_FAKE_PS_FAILS="1")
    assert result.returncode == 0, result.stderr
    assert "Backend is ready!" in result.stdout
    calls = [c for c in run.calls() if c.tool == "python"]
    dev = [*SLOTS, "--stack", "dev"]
    ps = [
        i
        for i, c in enumerate(calls)
        if c.argv == [*dev, "ps", "backend", "--format", "json"]
    ]
    order = [
        _index(calls, lambda c: c.argv == [*dev, "up", "-d", "--remove-orphans"]),
        ps[0],
        ps[1],
        _index(
            calls,
            lambda c: c.argv[: len(dev) + 2] == [*dev, "exec", "-T"]
            and "requests.get" in c.argv[-1],
        ),
        _index(calls, lambda c: c.argv == ["manage.py", "sync_prod_users"]),
        _index(calls, lambda c: c.argv == ["manage.py", "sync_prod_tournaments"]),
        _index(
            calls,
            lambda c: c.argv
            == ["manage.py", "populate_steam_matches", "--relink-users"],
        ),
        _index(
            calls,
            lambda c: c.argv[: len(dev) + 2] == [*dev, "exec", "-T"]
            and "auto_link_matches_for_tournament" in c.argv[-1],
        ),
        _index(calls, lambda c: c.argv == [*dev, "logs", "-f"]),
    ]
    assert len(ps) == 2 and order == sorted(order)
    steam = calls[order[6]]
    assert steam.test == "false" and steam.cwd == ROOT / "backend"


def test_dev_up_gives_up_waiting_and_still_syncs(run: Runner) -> None:
    result = run("dev::up", DF_BACKEND_WAIT_SECS="0")
    assert result.returncode == 0, result.stderr
    assert "Backend health check timed out, proceeding anyway" in result.stdout
    calls = run.calls()
    assert not any("ps" in c.argv and "backend" in c.argv for c in calls)
    assert calls[-1].argv == [*SLOTS, "--stack", "dev", "logs", "-f"]


def test_setup_stops_cleanly_when_no_slot_is_free(run: Runner) -> None:
    result = run("test::setup", DF_FAKE_ENSURE_FAIL="1")
    assert result.returncode == 1
    assert "all 12 slots are held" in result.stderr
    calls = run.calls()
    assert [c.argv[-1] for c in calls] == ["ensure"]


def test_each_local_playwright_run_gets_its_own_results_dir(
    run: Runner, tmp_path: Path
) -> None:
    results = tmp_path / "test-results"
    dirs = []
    for _ in range(2):
        assert run("test::pw::spec", "navigation").returncode == 0
        npx = run.calls()[-1]
        assert npx.tool == "npx"
        dirs.append(Path(npx.run_dir))
    assert dirs[0] != dirs[1]
    assert all(d.parent == results / "runs" and d.is_dir() for d in dirs)
    assert (results / "latest").resolve() == dirs[1]


def _spec_files(run: Runner, pattern: str) -> list[str]:
    result = run("test::pw::spec", pattern, "--headed")
    assert result.returncode == 0, result.stderr
    npx = run.calls()[-1]
    assert npx.tool == "npx"
    assert npx.argv[:2] == ["playwright", "test"]
    assert npx.argv[-2:] == ["--no-deps", "--headed"]
    return npx.argv[2:-2]


def _file(rel: str) -> str:
    return "/\\/e2e\\/" + rel.replace("/", "\\/") + "\\.spec\\.ts$/"


@pytest.mark.parametrize(
    "pattern",
    [
        "navigation",
        "navigation.spec.ts",
        "e2e/navigation.spec.ts",
        "tests/playwright/e2e/navigation.spec.ts",
        "frontend/tests/playwright/e2e/navigation.spec.ts",
    ],
)
def test_pw_spec_runs_exactly_the_named_file(run: Runner, pattern: str) -> None:
    assert _spec_files(run, pattern) == [_file("navigation")]


def test_pw_spec_takes_a_path_under_e2e(run: Runner) -> None:
    assert _spec_files(run, "events/roll-call") == [_file("events/roll-call")]


def test_pw_spec_runs_a_whole_directory(run: Runner) -> None:
    files = _spec_files(run, "dota-lobby")
    assert len(files) > 1
    assert all(f.startswith("/\\/e2e\\/dota-lobby\\/") for f in files)
    assert _spec_files(run, "dota-lobby/") == files


def test_pw_spec_exact_name_beats_partial_matches(run: Runner) -> None:
    files = _spec_files(run, "tournament")
    assert _file("mobile/tournament") in files
    assert _file("tournament/page") in files
    assert not any("tournaments" in f for f in files)


def test_pw_spec_runs_every_file_with_that_name(run: Runner) -> None:
    assert _spec_files(run, "page") == [
        _file("tournament/page"),
        _file("tournaments/page"),
    ]


def test_pw_spec_falls_back_to_a_partial_name(run: Runner) -> None:
    files = _spec_files(run, "roll-ca")
    assert _file("events/roll-call") in files


def test_pw_spec_fails_when_nothing_matches(run: Runner) -> None:
    result = run("test::pw::spec", "no-such-spec-anywhere")
    assert result.returncode != 0
    assert "no spec under frontend/tests/playwright/e2e matches" in result.stderr
    assert not run.calls()


def test_playwright_in_ci_keeps_the_flat_results_dir(run: Runner) -> None:
    assert run("test::pw::cicd-chromium", CI="true").returncode == 0
    assert run.calls()[-1].run_dir == ""


def test_playwright_keeps_a_callers_run_dir(run: Runner, tmp_path: Path) -> None:
    mine = str(tmp_path / "mine")
    assert run("test::pw::spec", "navigation", DF_PW_RUN_DIR=mine).returncode == 0
    assert run.calls()[-1].run_dir == mine
    assert not (tmp_path / "test-results").exists()


def test_playwright_runner_image_gets_the_run_dir(run: Runner, tmp_path: Path) -> None:
    _docker_stub(tmp_path)
    assert run("test::pw::spec", "navigation", DF_PW_CONTAINER="1").returncode == 0
    docker = run.calls()[-1]
    assert docker.tool == "docker" and docker.run_dir
    i = docker.argv.index("DF_PW_RUN_DIR")
    assert docker.argv[i - 1] == "-e"


def test_pw_run_dir_prunes_old_runs(tmp_path: Path) -> None:
    runs = tmp_path / "test-results" / "runs"
    for i in range(4):
        (runs / f"20200101T00000{i}Z-1").mkdir(parents=True)
    env = {
        **os.environ,
        "DF_PW_RESULTS_DIR": str(tmp_path / "test-results"),
        "DF_PW_KEEP_RUNS": "2",
    }
    out = subprocess.run(
        [str(ROOT / "scripts" / "pw-run-dir.sh"), str(tmp_path)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert sorted(p.name for p in runs.iterdir()) == [
        "20200101T000003Z-1",
        Path(out).name,
    ]
    assert (tmp_path / "test-results" / "latest").resolve() == Path(out)

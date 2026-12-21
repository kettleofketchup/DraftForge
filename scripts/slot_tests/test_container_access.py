"""container-access.sh against stub docker, podman and setfacl on a minimal PATH."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "container-access.sh"
TOOLS = ("bash", "env", "awk", "dirname", "id", "grep", "cat")
ROOTLESS = '["name=seccomp,profile=default","name=rootless"]'
ROOTFUL = '["name=seccomp,profile=default"]'
PODMAN_MAP = (
    f"         0       {os.getuid()}          1\n         1     100000      65536\n"
)


def _stub(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(f"#!{shutil.which('bash')}\n{body}")
    path.chmod(0o755)


@pytest.fixture
def host(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    """A bin dir holding only the tools the script needs, a DB dir, and the env."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in TOOLS:
        found = shutil.which(tool)
        assert found, tool
        (bin_dir / tool).symlink_to(found)
    db_dir = tmp_path / "backend"
    db_dir.mkdir()
    (db_dir / "test.db.sqlite3").write_bytes(b"db")
    env = {"PATH": str(bin_dir), "HOME": str(tmp_path)}
    return bin_dir, db_dir, env


def _setfacl_stub(bin_dir: Path, log: Path) -> None:
    _stub(bin_dir, "setfacl", f'printf "%s\\n" "$*" >> {log}\n')


def _docker_stub(bin_dir: Path, security: str) -> None:
    _stub(bin_dir, "docker", f"[[ $1 == info ]] && echo '{security}'\n")


def _run(
    env: dict[str, str], db: Path, mode: str = "db"
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPT), mode, str(db)], env=env, capture_output=True, text=True
    )


def test_rootless_podman_grants_the_mapped_uid(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path
) -> None:
    bin_dir, db_dir, env = host
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    _docker_stub(bin_dir, ROOTLESS)
    _stub(bin_dir, "podman", f"printf '{PODMAN_MAP}'\n")
    db = db_dir / "test.db.sqlite3"
    (db_dir / "test.db.sqlite3-wal").write_bytes(b"")
    result = _run(env, db)
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [
        f"-m u:100999:rwx,d:u:100999:rwx,d:u:{os.getuid()}:rwx -- {db_dir}",
        f"-m u:100999:rw-,m::rw- -- {db} {db}-wal",
    ]


def test_rootful_docker_is_a_no_op(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path
) -> None:
    bin_dir, db_dir, env = host
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    _docker_stub(bin_dir, ROOTFUL)
    result = _run(env, db_dir / "test.db.sqlite3")
    assert result.returncode == 0, result.stderr
    assert not log.exists()


def test_no_reachable_engine_is_a_no_op(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path
) -> None:
    bin_dir, db_dir, env = host
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    _stub(bin_dir, "docker", "exit 1\n")
    result = _run(env, db_dir / "test.db.sqlite3")
    assert result.returncode == 0, result.stderr
    assert not log.exists()


@pytest.mark.parametrize("override", ["", str(os.getuid())])
def test_override_skips_the_grant(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path, override: str
) -> None:
    bin_dir, db_dir, env = host
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    _docker_stub(bin_dir, ROOTLESS)
    _stub(bin_dir, "podman", f"printf '{PODMAN_MAP}'\n")
    result = _run(
        {**env, "DF_CONTAINER_HOST_UID": override}, db_dir / "test.db.sqlite3"
    )
    assert result.returncode == 0, result.stderr
    assert not log.exists()


def test_override_sets_the_uid(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path
) -> None:
    bin_dir, db_dir, env = host
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    db = db_dir / "test.db.sqlite3"
    result = _run({**env, "DF_CONTAINER_HOST_UID": "4242"}, db)
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [
        f"-m u:4242:rwx,d:u:4242:rwx,d:u:{os.getuid()}:rwx -- {db_dir}",
        f"-m u:4242:rw-,m::rw- -- {db}",
    ]


def test_missing_setfacl_warns_and_succeeds(
    host: tuple[Path, Path, dict[str, str]],
) -> None:
    _, db_dir, env = host
    result = _run({**env, "DF_CONTAINER_HOST_UID": "4242"}, db_dir / "test.db.sqlite3")
    assert result.returncode == 0, result.stderr
    assert "setfacl not found" in result.stderr


def test_setfacl_failure_warns_and_succeeds(
    host: tuple[Path, Path, dict[str, str]],
) -> None:
    bin_dir, db_dir, env = host
    _stub(bin_dir, "setfacl", "exit 1\n")
    result = _run({**env, "DF_CONTAINER_HOST_UID": "4242"}, db_dir / "test.db.sqlite3")
    assert result.returncode == 0, result.stderr
    assert "could not grant" in result.stderr


@pytest.mark.skipif(shutil.which("setfacl") is None, reason="setfacl not installed")
def test_real_acl_gives_the_uid_write_and_a_rw_mask(tmp_path: Path) -> None:
    # An inherited default ACL leaves the entry rwx and the mask r-- after a 0644
    # chmod, so the uid cannot write; the grant must not widen that stray x to group.
    getfacl = shutil.which("getfacl")
    assert getfacl
    db_dir = tmp_path / "backend"
    db_dir.mkdir()
    uid = "4242"
    if subprocess.run(["setfacl", "-m", f"d:u:{uid}:rwX", str(db_dir)]).returncode:
        pytest.skip("filesystem without ACL support")
    db = db_dir / "test.db.sqlite3"
    db.write_bytes(b"db")
    db.chmod(0o644)
    env = {**os.environ, "DF_CONTAINER_HOST_UID": uid}
    for _ in range(2):
        result = _run(env, db)
        assert result.returncode == 0, result.stderr
    acl = subprocess.run(
        [getfacl, "-cp", str(db)], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert f"user:{uid}:rw-" in acl
    assert "mask::rw-" in acl
    assert "other::r--" in acl
    [group] = [line for line in acl if line.startswith("group::")]
    assert "x" not in group.split("effective:")[-1]
    dir_acl = subprocess.run(
        [getfacl, "-cp", str(db_dir)], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert f"user:{uid}:rwx" in dir_acl


def test_dir_mode_grants_owned_entries_below_the_dir_only(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path
) -> None:
    bin_dir, db_dir, env = host
    for tool in ("find",):
        found = shutil.which(tool)
        assert found
        (bin_dir / tool).symlink_to(found)
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    media = db_dir / "media"
    (media / "mmr_requests").mkdir(parents=True)
    (media / "mmr_requests" / "a.png").write_bytes(b"")
    result = _run({**env, "DF_CONTAINER_HOST_UID": "4242"}, media, "dir")
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == [
        f"-m u:4242:rwx -- {media} {media / 'mmr_requests'}",
        f"-m u:4242:rw-,m::rw- -- {media / 'mmr_requests' / 'a.png'}",
    ]


def test_dir_mode_skips_a_missing_dir(
    host: tuple[Path, Path, dict[str, str]], tmp_path: Path
) -> None:
    bin_dir, db_dir, env = host
    log = tmp_path / "setfacl"
    _setfacl_stub(bin_dir, log)
    result = _run({**env, "DF_CONTAINER_HOST_UID": "4242"}, db_dir / "media", "dir")
    assert result.returncode == 0, result.stderr
    assert not log.exists()


@pytest.mark.parametrize(
    "argv", [[], ["db"], ["dir"], ["dir", "a", "b"], ["remapped", "a"], ["x", "a"]]
)
def test_bad_usage_exits_2(argv: list[str]) -> None:
    result = subprocess.run([str(SCRIPT), *argv], capture_output=True, text=True)
    assert result.returncode != 0
    assert "usage" in result.stderr


@pytest.mark.skipif(shutil.which("setfacl") is None, reason="setfacl not installed")
def test_real_dir_mode_gives_the_uid_write_on_the_tree(tmp_path: Path) -> None:
    getfacl = shutil.which("getfacl")
    assert getfacl
    media = tmp_path / "backend" / "media"
    (media / "sub").mkdir(parents=True)
    (media / "sub" / "a.png").write_bytes(b"")
    result = _run({**os.environ, "DF_CONTAINER_HOST_UID": "4242"}, media, "dir")
    assert result.returncode == 0, result.stderr

    def acl(p: Path) -> list[str]:
        return subprocess.run(
            [getfacl, "-cp", str(p)], capture_output=True, text=True, check=True
        ).stdout.splitlines()

    assert "user:4242:rwx" in acl(media) and "user:4242:rwx" in acl(media / "sub")
    assert "user:4242:rw-" in acl(media / "sub" / "a.png")
    assert not any(line.startswith("user:4242") for line in acl(media.parent))


@pytest.mark.parametrize(
    ("security", "override", "code"),
    [
        (ROOTLESS, None, 0),
        (ROOTFUL, None, 1),
        (ROOTLESS, "", 1),
        (ROOTLESS, str(os.getuid()), 1),
        (ROOTFUL, "4242", 0),
    ],
)
def test_remapped_reports_whether_uid_1000_is_remapped(
    host: tuple[Path, Path, dict[str, str]],
    security: str,
    override: str | None,
    code: int,
) -> None:
    bin_dir, _, env = host
    _docker_stub(bin_dir, security)
    _stub(bin_dir, "podman", f"printf '{PODMAN_MAP}'\n")
    if override is not None:
        env = {**env, "DF_CONTAINER_HOST_UID": override}
    result = subprocess.run(
        [str(SCRIPT), "remapped"], env=env, capture_output=True, text=True
    )
    assert result.returncode == code, result.stderr
    assert result.stdout == "" and result.stderr == ""


@pytest.mark.skipif(shutil.which("setfacl") is None, reason="setfacl not installed")
def test_real_sidecars_created_later_inherit_write_for_both(tmp_path: Path) -> None:
    getfacl = shutil.which("getfacl")
    assert getfacl
    db_dir = tmp_path / "backend"
    db_dir.mkdir()
    db = db_dir / "test.db.sqlite3"
    db.write_bytes(b"db")
    result = _run({**os.environ, "DF_CONTAINER_HOST_UID": "4242"}, db)
    assert result.returncode == 0, result.stderr

    def created(name: str, mode: int) -> list[str]:
        fd = os.open(db_dir / name, os.O_CREAT | os.O_WRONLY, mode)
        os.close(fd)
        return subprocess.run(
            [getfacl, "-cpn", str(db_dir / name)],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

    # SQLite opens sidecars with the DB's mode, 0664 once the DB's mask is rw.
    old_umask = os.umask(0o002)
    try:
        wal = created("test.db.sqlite3-wal", 0o664)
        other = created("notes.txt", 0o644)
    finally:
        os.umask(old_umask)
    assert "user:4242:rwx\t#effective:rw-" in wal and "mask::rw-" in wal
    assert f"user:{os.getuid()}:rwx\t#effective:rw-" in wal
    # A plain 0644 file gets no write for the subuid: the mask caps it.
    assert "user:4242:rwx\t#effective:r--" in other


def _getfacl(path: Path) -> list[str]:
    getfacl = shutil.which("getfacl")
    assert getfacl
    return subprocess.run(
        [getfacl, "-cpn", str(path)], capture_output=True, text=True, check=True
    ).stdout.splitlines()


@pytest.mark.skipif(shutil.which("setfacl") is None, reason="setfacl not installed")
def test_real_dirs_created_later_stay_traversable(tmp_path: Path) -> None:
    # A new app arriving under backend/ in a merge must stay importable.
    db_dir = tmp_path / "backend"
    db_dir.mkdir()
    db = db_dir / "test.db.sqlite3"
    db.write_bytes(b"db")
    result = _run({**os.environ, "DF_CONTAINER_HOST_UID": "4242"}, db)
    assert result.returncode == 0, result.stderr
    (db_dir / "newapp" / "migrations").mkdir(parents=True)
    for d in (db_dir / "newapp", db_dir / "newapp" / "migrations"):
        acl = _getfacl(d)
        assert "user:4242:rwx" in acl, acl
        assert f"user:{os.getuid()}:rwx" in acl, acl


@pytest.mark.skipif(shutil.which("setfacl") is None, reason="setfacl not installed")
def test_real_rerun_repairs_dirs_that_inherited_rw_defaults(tmp_path: Path) -> None:
    db_dir = tmp_path / "backend"
    db_dir.mkdir()
    db = db_dir / "test.db.sqlite3"
    db.write_bytes(b"db")
    (db_dir / "untouched").mkdir()
    uid = "4242"
    if subprocess.run(
        [
            "setfacl",
            "-m",
            f"u:{uid}:rwx,d:u:{uid}:rw-,d:u:{os.getuid()}:rw-",
            str(db_dir),
        ]
    ).returncode:
        pytest.skip("filesystem without ACL support")
    broken = [db_dir / "newapp", db_dir / "newapp" / "sub dir", db_dir / "a\\b"]
    for d in broken:
        d.mkdir(parents=True)
    assert "user:4242:rw-" in _getfacl(broken[0])
    result = _run({**os.environ, "DF_CONTAINER_HOST_UID": uid}, db)
    assert result.returncode == 0, result.stderr
    for d in broken:
        acl = _getfacl(d)
        assert "user:4242:rwx" in acl and "default:user:4242:rwx" in acl, (d, acl)
    assert not any("4242" in line for line in _getfacl(db_dir / "untouched"))

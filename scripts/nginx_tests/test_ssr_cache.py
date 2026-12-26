"""SSR cache key and bypass rules of nginx/default.template.conf.

Runs the repo's template and entrypoint on the nginx/Dockerfile base image in
front of stub_upstream.py, on a throwaway network with a random local port. The
frontend stub starts through frontend/docker-build-id.sh, which writes the
build id into a volume shared with nginx, as in the compose files.
"""

import http.client
import os
import re
import shutil
import ssl
import subprocess
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NGINX = ROOT / "nginx"
STUB = Path(__file__).with_name("stub_upstream.py")
BUILD_ID_SCRIPT = ROOT / "frontend/docker-build-id.sh"
MANIFEST_HASH = "0a1b2c3d"
LABEL = "df.nginx-cache-test"


def _base_image() -> str:
    m = re.search(r"^FROM\s+(\S+)", (NGINX / "Dockerfile").read_text(), re.M)
    assert m
    return m.group(1)


def _docker(*args: str, check: bool = True) -> str:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=check
    ).stdout.strip()


def _discard(*names: str) -> None:
    # Kill first: podman's rm -f waits 10s for PID 1 to honour SIGTERM.
    _docker("kill", *names, check=False)
    _docker("rm", "-f", *names, check=False)


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "info"], capture_output=True).returncode == 0


@pytest.fixture(scope="module")
def image() -> str:
    if not _docker_available():
        if os.environ.get("CI"):
            pytest.fail("docker is required in CI")
        pytest.skip("docker not available")
    img = _base_image()
    if subprocess.run(
        ["docker", "image", "inspect", img], capture_output=True
    ).returncode:
        _docker("pull", "-q", img)
    return img


@dataclass
class Response:
    status: int
    cache: str
    build: str
    body: dict[str, str]


@dataclass
class Stack:
    image: str
    run: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    port: int = 0
    containers: list[str] = field(default_factory=list)
    assets: Path | None = None
    node_env: str = "production"

    @property
    def net(self) -> str:
        return f"df-nginx-cache-test-{self.run}"

    @property
    def volume(self) -> str:
        return f"{self.net}-frontend-build"

    @property
    def nginx(self) -> str:
        return f"{self.net}-nginx"

    def stub(self, alias: str, port: int, instance: str, mode: str = "none") -> str:
        """mode: "manifest" (production build), "per-start" (dev server) or "none"."""
        name = f"{self.net}-{alias}-{instance}"
        args = ["-e", f"STUB_INSTANCE={instance}", "-v", f"{STUB}:/stub.py:ro"]
        cmd = ["python3", "/stub.py", str(port)]
        if alias == "frontend":
            args += ["-v", f"{self.volume}:/run/df"]
        if mode != "none":
            args += ["-v", f"{BUILD_ID_SCRIPT}:/build-id.sh:ro"]
            cmd = [
                "sh",
                "/build-id.sh",
                *(["--per-start"] if mode == "per-start" else []),
                *cmd,
            ]
        if mode == "manifest":
            assert self.assets
            args += ["-v", f"{self.assets}:/app/build/client/assets:ro"]
        _docker(
            "run",
            "-d",
            "--name",
            name,
            "--label",
            f"{LABEL}={self.run}",
            "--network",
            self.net,
            "--network-alias",
            alias,
            *args,
            "--entrypoint",
            cmd[0],
            self.image,
            *cmd[1:],
        )
        self.containers.append(name)
        return name

    def start_nginx(self) -> None:
        ssl_dir = NGINX / "data/ssl"
        live = "/etc/letsencrypt/live/dota.kettle.sh"
        _docker(
            "run",
            "-d",
            "--name",
            self.nginx,
            "--label",
            f"{LABEL}={self.run}",
            "--network",
            self.net,
            "-p",
            "127.0.0.1::443",
            "-e",
            "DOMAIN=localhost",
            "-e",
            f"NODE_ENV={self.node_env}",
            "-e",
            "UPSTREAM_WATCH_INTERVAL=1",
            "-v",
            f"{NGINX / 'default.template.conf'}:/etc/nginx/templates/default.template.conf:ro",
            "-v",
            f"{NGINX / 'entrypoint.sh'}:/df-entrypoint.sh:ro",
            "-v",
            f"{self.volume}:/run/df:ro",
            "-v",
            f"{ssl_dir / 'cert.crt'}:{live}/fullchain.pem:ro",
            "-v",
            f"{ssl_dir / 'cert.key'}:{live}/privkey.pem:ro",
            "--entrypoint",
            "sh",
            self.image,
            "/df-entrypoint.sh",
        )
        self.containers.append(self.nginx)
        self.port = int(
            _docker("port", self.nginx, "443/tcp").splitlines()[0].rsplit(":", 1)[1]
        )
        self.wait_for(lambda: self.get("/__ready", "df-locale=en").status == 200)

    def get(
        self,
        path: str,
        cookie: str = "",
        *,
        host: str = "localhost",
        headers: dict[str, str] | None = None,
    ) -> Response:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        conn = http.client.HTTPSConnection(
            "127.0.0.1", self.port, timeout=5, context=ctx
        )
        try:
            conn.request(
                "GET",
                path,
                headers={
                    "Host": host,
                    **({"Cookie": cookie} if cookie else {}),
                    **(headers or {}),
                },
            )
            r = conn.getresponse()
            text = r.read().decode()
            return Response(
                r.status,
                r.getheader("X-Cache-Status", ""),
                r.getheader("X-Frontend-Build", ""),
                dict(kv.split("=", 1) for kv in text.split() if "=" in kv),
            )
        finally:
            conn.close()

    def wait_for(self, ok: Callable[[], bool], timeout: float = 20) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if ok():
                    return
            except (OSError, http.client.HTTPException):
                pass
            if time.monotonic() > deadline:
                logs = _docker("logs", "--tail", "30", self.nginx, check=False)
                pytest.fail(f"timed out; nginx logs:\n{logs}")
            time.sleep(0.2)

    def get_build(self, path: str, build: str) -> Response:
        """The first response for path that nginx served with build in its key."""
        seen: list[Response] = []
        self.wait_for(
            lambda: seen.append(self.get(path, EN)) or seen[-1].build == build
        )
        return seen[-1]

    def build_id(self) -> str:
        return _docker(
            "exec", self.nginx, "cat", "/run/df/frontend-build-id", check=False
        )

    def ip(self, name: str) -> str:
        return _docker(
            "inspect",
            "-f",
            "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
            name,
        )

    def remove(self, name: str) -> None:
        _discard(name)
        self.containers.remove(name)


EN = "df-locale=en"


@contextmanager
def stack(
    image: str, assets: Path, mode: str = "manifest", node_env: str = "production"
) -> Iterator[Stack]:
    s = Stack(image, assets=assets, node_env=node_env)
    _docker("network", "create", "--label", f"{LABEL}={s.run}", s.net)
    _docker("volume", "create", "--label", f"{LABEL}={s.run}", s.volume)
    try:
        s.stub("backend", 8000, "backend")
        s.stub("frontend", 3000, "A", mode)
        s.start_nginx()
        yield s
    finally:
        if s.containers:
            _discard(*s.containers)
        _docker("network", "rm", s.net, check=False)
        _docker("volume", "rm", "-f", s.volume, check=False)


@pytest.fixture(scope="module")
def assets(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("assets")
    (d / f"manifest-{MANIFEST_HASH}.js").write_text("")
    d.chmod(0o755)
    return d


@pytest.fixture(scope="module")
def shared(image: str, assets: Path) -> Iterator[Stack]:
    with stack(image, assets) as s:
        s.get_build("/", MANIFEST_HASH)
        yield s


def test_query_string_is_part_of_the_key(shared: Stack) -> None:
    first = shared.get("/events?q=a", EN)
    again = shared.get("/events?q=a", EN)
    assert (first.cache, again.cache) == ("MISS", "HIT")
    assert again.body == first.body

    for path in ["/events?q=b", "/events"]:
        r = shared.get(path, EN)
        assert r.cache == "MISS", path
        assert r.body["uri"] == path

    assert shared.get("/events?q=a", EN).body == first.body


def test_locale_and_session_get_their_own_entries(shared: Stack) -> None:
    variants = {
        "en": EN,
        "es": "df-locale=es",
        "en-session": f"{EN}; sessionid=abc",
    }
    seen = {}
    for name, cookie in variants.items():
        r = shared.get("/locale", cookie)
        assert r.cache == "MISS", name
        seen[name] = r.body
    assert seen["es"]["locale"] == "es"
    assert seen["en-session"]["session"] == "1"
    for name, cookie in variants.items():
        r = shared.get("/locale", cookie)
        assert (r.cache, r.body) == ("HIT", seen[name]), name

    suffixed = shared.get("/locale", f"{EN}; sessionid-dev=abc")
    assert (suffixed.cache, suffixed.body) == ("HIT", seen["en-session"])


@pytest.mark.parametrize("path", ["/x", "/x.data"])
def test_same_path_on_two_hosts_is_cached_separately(shared: Stack, path: str) -> None:
    hosts = ["a.localhost", "b.localhost"]
    first = {host: shared.get(path, EN, host=host) for host in hosts}
    assert [r.cache for r in first.values()] == ["MISS", "MISS"]
    assert first[hosts[0]].body["n"] != first[hosts[1]].body["n"]
    for host in hosts:
        again = shared.get(path, EN, host=host)
        assert (again.cache, again.body) == ("HIT", first[host].body), host


@pytest.mark.parametrize(
    ("path", "cookie"),
    [("/no-store", EN), ("/set-cookie", EN), ("/first-lang?lang=es", "")],
)
def test_uncacheable_responses_are_not_stored(
    shared: Stack, path: str, cookie: str
) -> None:
    first = shared.get(path, cookie)
    again = shared.get(path, cookie)
    assert "HIT" not in (first.cache, again.cache)
    assert again.body["n"] != first.body["n"]


def test_first_visit_without_cookies_is_cached(shared: Stack) -> None:
    host = "first-visit.localhost"
    first = shared.get("/", host=host)
    again = shared.get("/", host=host)
    assert (first.cache, again.cache) == ("MISS", "HIT")
    assert again.body == first.body


def test_page_in_another_language_than_its_key_is_not_stored(shared: Stack) -> None:
    odd = {"Accept-Language": "en;q=0.5,es;q=0.9"}
    assert shared.get("/odd-language", headers=odd).body["cache_locale"] == "en"
    assert shared.get("/odd-language").cache == "MISS"


@pytest.mark.parametrize(
    ("accept_language", "key_locale"),
    [
        ("es-MX,es;q=0.9", "es"),
        ("*,es;q=0.5", "en"),
        ("en;q=0.5,es;q=0.9", "en"),
        ("es;q=0.5,en;q=0.9", "es"),
        ("est,en", "es"),
        ("en-US,en;q=0.9", "en"),
        ("fr", "en"),
    ],
)
def test_upstream_is_told_the_locale_in_the_key(
    shared: Stack, accept_language: str, key_locale: str
) -> None:
    accept = {"Accept-Language": accept_language}
    told = shared.get(f"/told?{uuid.uuid4().hex}", headers=accept)
    assert told.body["cache_locale"] == key_locale

    for cookie_locale in ("en", "es"):
        shared.get("/keyed", f"df-locale={cookie_locale}")
    keyed = shared.get("/keyed", headers=accept)
    assert (keyed.cache, keyed.body["locale"]) == ("HIT", key_locale)


def test_client_cannot_choose_the_key_locale(shared: Stack) -> None:
    r = shared.get("/forged-locale", headers={"X-DF-Cache-Locale": "es"})
    assert r.body["cache_locale"] == "en"


def test_production_build_keys_on_its_manifest_hash(shared: Stack) -> None:
    r = shared.get("/manifest", EN)
    assert (r.build, r.body["instance"]) == (MANIFEST_HASH, MANIFEST_HASH)


def test_new_frontend_container_does_not_get_old_html(image: str, assets: Path) -> None:
    with stack(image, assets) as s:
        old = s.get_build("/swap?q=1", MANIFEST_HASH)
        assert s.get("/swap?q=1", EN).cache == "HIT"

        a = next(c for c in s.containers if c.endswith("-frontend-A"))
        a_ip = s.ip(a)
        s.remove(a)
        b_ip = s.ip(s.stub("frontend", 3000, "B", "per-start"))
        build = s.build_id()
        assert build and build != MANIFEST_HASH

        r = s.get_build("/swap?q=1", build)
        assert (r.cache, r.body["instance"]) == (
            "MISS",
            build,
        ), f"frontend {a_ip} -> {b_ip}; old {old.body}"
        assert s.get("/swap?q=1", EN).cache == "HIT"


def test_new_build_id_rekeys_without_an_address_change(
    image: str, assets: Path
) -> None:
    with stack(image, assets) as s:
        s.get_build("/rebuild", MANIFEST_HASH)
        assert s.get("/rebuild", EN).cache == "HIT"

        frontend = next(c for c in s.containers if c.endswith("-frontend-A"))
        _docker(
            "exec", frontend, "sh", "-c", "echo rebuilt > /run/df/frontend-build-id"
        )

        r = s.get_build("/rebuild", "rebuilt")
        assert (r.cache, r.body["instance"]) == ("MISS", "rebuilt")


@pytest.mark.parametrize("node_env", ["dev", "development", "test", "", "unknown"])
def test_nonproduction_bypasses_cache_without_a_restart(
    image: str, assets: Path, node_env: str
) -> None:
    with stack(image, assets, mode="per-start", node_env=node_env) as s:
        build = s.build_id()
        assert build
        first = s.get_build("/live-hmr", build)
        again = s.get("/live-hmr", EN)
        assert (first.cache, again.cache) == ("BYPASS", "BYPASS")
        assert first.body["n"] != again.body["n"]
        assert first.build == again.build == s.build_id() == build


def test_no_build_id_bypasses_the_cache(image: str, assets: Path) -> None:
    with stack(image, assets, mode="none") as s:
        first = s.get("/bypass", EN)
        again = s.get("/bypass", EN)
        assert (first.cache, again.cache) == ("BYPASS", "BYPASS")
        assert first.build == ""
        assert again.body["n"] != first.body["n"]

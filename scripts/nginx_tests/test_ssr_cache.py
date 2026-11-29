"""SSR cache key and bypass rules of nginx/default.template.conf.

Runs the repo's template and entrypoint on the nginx/Dockerfile base image in
front of stub_upstream.py, on a throwaway network with a random local port.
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
    body: dict[str, str]


@dataclass
class Stack:
    image: str
    run: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    port: int = 0
    containers: list[str] = field(default_factory=list)

    @property
    def net(self) -> str:
        return f"df-nginx-cache-test-{self.run}"

    @property
    def nginx(self) -> str:
        return f"{self.net}-nginx"

    def stub(self, alias: str, port: int, instance: str) -> str:
        name = f"{self.net}-{alias}-{instance}"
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
            "-e",
            f"STUB_INSTANCE={instance}",
            "-v",
            f"{STUB}:/stub.py:ro",
            "--entrypoint",
            "python3",
            self.image,
            "/stub.py",
            str(port),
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
            "UPSTREAM_WATCH_INTERVAL=1",
            "-v",
            f"{NGINX / 'default.template.conf'}:/etc/nginx/templates/default.template.conf:ro",
            "-v",
            f"{NGINX / 'entrypoint.sh'}:/df-entrypoint.sh:ro",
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

    def get(self, path: str, cookie: str = "") -> Response:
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
                headers={"Host": "localhost", **({"Cookie": cookie} if cookie else {})},
            )
            r = conn.getresponse()
            text = r.read().decode()
            return Response(
                r.status,
                r.getheader("X-Cache-Status", ""),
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


@contextmanager
def stack(image: str) -> Iterator[Stack]:
    s = Stack(image)
    _docker("network", "create", "--label", f"{LABEL}={s.run}", s.net)
    try:
        s.stub("backend", 8000, "backend")
        s.stub("frontend", 3000, "A")
        s.start_nginx()
        yield s
    finally:
        if s.containers:
            _discard(*s.containers)
        _docker("network", "rm", s.net, check=False)


@pytest.fixture(scope="module")
def shared(image: str) -> Iterator[Stack]:
    with stack(image) as s:
        yield s


EN = "df-locale=en"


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


@pytest.mark.parametrize(
    ("path", "cookie"),
    [("/no-store", EN), ("/set-cookie", EN), ("/no-locale-cookie", "")],
)
def test_uncacheable_responses_are_not_stored(
    shared: Stack, path: str, cookie: str
) -> None:
    first = shared.get(path, cookie)
    again = shared.get(path, cookie)
    assert "HIT" not in (first.cache, again.cache)
    assert again.body["n"] != first.body["n"]


def test_new_frontend_container_does_not_get_old_html(image: str) -> None:
    with stack(image) as s:
        old = s.get("/swap?q=1", EN)
        assert (old.body["instance"], s.get("/swap?q=1", EN).cache) == ("A", "HIT")

        a = next(c for c in s.containers if c.endswith("-frontend-A"))
        a_ip = s.ip(a)
        s.remove(a)
        b_ip = s.ip(s.stub("frontend", 3000, "B"))
        s.wait_for(lambda: s.get("/__probe", EN).body.get("instance") == "B")

        r = s.get("/swap?q=1", EN)
        key = _docker(
            "exec", s.nginx, "cat", "/etc/nginx/df/frontend.conf", check=False
        )
        assert (r.cache, r.body["instance"]) == (
            "MISS",
            "B",
        ), f"frontend A {a_ip} -> B {b_ip}; nginx {key}"
        assert s.get("/swap?q=1", EN).cache == "HIT"


def test_unknown_frontend_bypasses_the_cache(image: str) -> None:
    with stack(image) as s:
        _docker(
            "exec",
            s.nginx,
            "sh",
            "-c",
            "printf 'set $df_frontend \"\";\\n' > /etc/nginx/df/frontend.conf && nginx -s reload",
        )
        s.wait_for(lambda: s.get("/__probe", EN).cache == "BYPASS")
        first = s.get("/bypass", EN)
        again = s.get("/bypass", EN)
        assert (first.cache, again.cache) == ("BYPASS", "BYPASS")
        assert again.body["n"] != first.body["n"]

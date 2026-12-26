import http.client
import json
import threading
import time
from pathlib import Path

import pytest

from bangla_voice import server
from bangla_voice.engines import registry

from conftest import FAKE


class Client:
    def __init__(self, srv):
        self.srv, self.cookie = srv, f"bvs{srv.server_port}={srv.app.token}"

    def raw(self, method, path, body=None, headers=None, cookie=True):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=20)
        c.request(method, path, body, {**({"Cookie": self.cookie} if cookie else {}), **(headers or {})})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r, data

    def __call__(self, method, path, body=None):
        r, data = self.raw(method, path, None if body is None else json.dumps(body))
        return r.status, json.loads(data)


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setitem(registry.ENGINES, "fake", FAKE)
    srv = server.make_server(tmp_path / "data")
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield Client(srv)
    srv.shutdown()
    srv.app.studio.close()
    srv.server_close()


def upload(web, path):
    r, data = web.raw("PUT", "/api/upload?name=" + Path(path).name.replace(" ", "%20"), Path(path).read_bytes())
    assert r.status == 200, data
    return json.loads(data)["upload"]


def test_needs_the_session_cookie_and_a_local_host(web):
    assert web.raw("GET", "/api/state", cookie=False)[0].status == 403
    assert web.raw("GET", "/api/state", headers={"Host": "evil.example"})[0].status == 403
    assert web.raw("POST", "/api/settings", "{}", {"Origin": "https://evil.example"})[0].status == 403
    assert web.raw("GET", "/open?key=wrong", cookie=False)[0].status == 403
    r, _ = web.raw("GET", f"/open?key={web.srv.app.token}", cookie=False)
    assert r.status == 303 and "HttpOnly" in r.headers["Set-Cookie"] and "SameSite=Strict" in r.headers["Set-Cookie"]


def test_files_outside_the_library_are_not_served(web, recording):
    for p in ("/etc/passwd", str(recording), "../../etc/passwd"):
        assert web.raw("GET", "/media?path=" + p.replace(" ", "%20"))[0].status == 400
    assert web.raw("GET", "/../server.py")[0].status == 404
    assert web.raw("GET", "/%2e%2e/server.py")[0].status == 404
    assert web("POST", "/api/edit", {"path": str(recording)})[0] == 400


def test_upload_clone_generate_play_and_delete(web, recording):
    up = upload(web, recording)
    assert web("POST", "/api/inspect", {"upload": up})[1]["analysis"]["verdict"] == "good"
    code, err = web("POST", "/api/voices", {"name": "রহিম", "uploads": [up], "consent": False})
    assert code == 400 and "Confirm" in err["error"]
    v = web("POST", "/api/voices", {"name": "রহিম", "uploads": [up], "consent": True})[1]
    ask = lambda: web("POST", "/api/generate", {"voice": v["id"], "text": "আজকে আবহাওয়া ভালো।", "engine": "fake"})[1]["job"]
    jid = ask()
    assert ask() == jid
    for _ in range(200):
        j = web("GET", f"/api/jobs/{jid}")[1]
        assert j["status"] != "queued" or j["waiting"]
        if j["status"] not in ("queued", "running"):
            break
        time.sleep(0.05)
    assert j["status"] == "done", j["error"]
    assert web("GET", "/api/state")[1]["tuning"]["batch"] == 2
    assert web("POST", "/api/settings", {"measure_again": True})[0] == 200 and web("GET", "/api/state")[1]["tuning"] is None
    r, data = web.raw("GET", "/media?path=" + j["output"], headers={"Range": "bytes=0-3"})
    assert r.status == 206 and data == b"RIFF"
    x = web("POST", f"/api/jobs/{jid}/export", {"format": "mp3", "bitrate": 128})[1]
    assert Path(x["path"]).is_file()
    e = web("POST", "/api/edit", {"path": j["output"], "speed": 1.2, "gain_db": -3, "fade_in": 0.05})[1]
    assert Path(e["path"]).is_file() and Path(j["output"]).is_file()
    assert web("DELETE", f"/api/voices/{v['id']}")[0] == 200 and web("GET", "/api/state")[1]["voices"] == []


def test_bad_requests_get_a_message_not_a_crash(web):
    for method, path, body in (("POST", "/api/generate", {}), ("POST", "/api/generate", {"voice": "x", "text": "y"}), ("POST", "/api/inspect", {}),
                               ("POST", "/api/inspect", {"upload": "../../x"}), ("POST", "/api/settings", {"engine": "nope"}), ("POST", "/api/srt", {"srt": "hello"})):
        code, out = web(method, path, body)
        assert code == 400 and out["error"], path
    assert web.raw("POST", "/api/settings", "[1]")[0].status == 400
    assert web.raw("PUT", "/api/upload?name=x.exe", b"MZ")[0].status == 400
    assert web("GET", "/api/nothing")[0] == 404


def test_a_second_window_keeps_the_uploads_of_the_first(web, recording):
    up = upload(web, recording)
    (web.srv.app.studio.dir / "uploads" / "999999999").mkdir()
    other = server.App(web.srv.app.studio.dir)
    other.studio.close()
    assert web.srv.app.upload(up).is_file() and not (web.srv.app.studio.dir / "uploads" / "999999999").exists()

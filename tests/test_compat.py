import json, shutil, subprocess, threading, time, socket
from http.server import BaseHTTPRequestHandler, HTTPServer
import pytest
from HM_requests import Request, MyResponse


class H(BaseHTTPRequestHandler):
    def _go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode() if n else ""
        if self.path == "/slow":
            time.sleep(1.5)
        out = json.dumps({"method": self.command, "path": self.path, "body": body}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(out)
    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = _go
    def log_message(self, *a): pass


@pytest.fixture(scope="module")
def http():
    s = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()


def test_metodi_http_invariati(http):
    assert Request.get(http + "/a").json()["method"] == "GET"
    r = Request.post(http + "/a", payload={"x": 1})
    assert r.status_code == 200 and json.loads(r.json()["body"]) == {"x": 1}
    assert Request.put(http + "/a", payload={"y": 2}).json()["method"] == "PUT"
    assert Request.delete(http + "/a").json()["method"] == "DELETE"


def test_patch_nuovo(http):
    assert Request.patch(http + "/a", payload={"z": 3}).json()["method"] == "PATCH"


def test_timeout_opt_in(http):
    assert Request.get(http + "/slow").status_code == 200                 # default storico: nessun timeout
    import requests as rq
    with pytest.raises(rq.exceptions.Timeout):
        Request.get(http + "/slow", timeout=0.3)
    Request.default_timeout = 0.3
    try:
        with pytest.raises(rq.exceptions.Timeout):
            Request.get(http + "/slow")
    finally:
        Request.default_timeout = None


def test_https_non_solleva_piu_valueerror():
    import requests as rq
    with pytest.raises(rq.exceptions.RequestException):                   # connessione rifiutata, non ValueError
        Request.get("https://127.0.0.1:1/", timeout=1)


def test_protocollo_sconosciuto():
    with pytest.raises(ValueError):
        Request.get("ftp://x/y")


def test_json_su_content_dict():
    assert MyResponse(200, {"a": 1}).json() == {"a": 1}
    assert MyResponse(200, b"non json").json() is None


@pytest.mark.skipif(not shutil.which("mosquitto"), reason="mosquitto non installato")
def test_mqtt_publish_e_consegna():
    import paho.mqtt.client as mqtt
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    broker = subprocess.Popen(["mosquitto", "-p", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1)
        got = []
        sub = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        sub.on_message = lambda c, u, m: got.append(m.payload.decode())
        sub.connect("127.0.0.1", port); sub.subscribe("alerts", 2); sub.loop_start(); time.sleep(0.5)
        r = Request.post(f"mqtt://127.0.0.1:{port}", payload={"id": 123, "status": "ok"}, topic="alerts")
        assert r.status_code == 200 and r.json() == {"status": "ok", "response": "sent"}
        assert json.loads(r.text)["status"] == "ok"
        time.sleep(1); sub.loop_stop()
        assert got and json.loads(got[0]) == {"id": 123, "status": "ok"}
        # senza porta nell'URL usa 1883 (qui chiuso -> errore gestito, non eccezione)
        assert Request.post("mqtt://127.0.0.1", payload={"a": 1}, topic="t").status_code in (500, 503)
    finally:
        broker.terminate()

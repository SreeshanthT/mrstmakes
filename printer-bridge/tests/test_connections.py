import json
import logging

import pytest
import requests

from msm_bridge import config
from msm_bridge.api import ApiError, OpsApi
from msm_bridge.bambu import PUSHALL, BambuPrinter
from msm_bridge.ftps import candidate_paths, fetch_3mf


# --- printer session --------------------------------------------------------------------------------
def test_connect_logs_in_subscribes_and_asks_for_everything(info, fake_mqtt):
    printer = BambuPrinter(info, client_factory=fake_mqtt)
    client = fake_mqtt.made[0]
    printer.start()
    names = [c[0] for c in client.calls]
    assert ("username_pw_set", ("bblp", "a1B2c3D4"), {}) in client.calls
    assert "connect_async" in names and "loop_start" in names
    assert ("connect_async", ("192.168.1.40", 8883), {"keepalive": 30}) in client.calls
    client.connected(0)
    assert printer.connected
    assert ("subscribe", ("device/03919C123456789/report",), {}) in client.calls
    published = [c for c in client.calls if c[0] == "publish"][0]
    assert published[1][0] == "device/03919C123456789/request"
    assert json.loads(published[1][1]) == PUSHALL


def test_messages_update_state_and_signal_a_change(info, fake_mqtt, a1_messages):
    changes = []
    printer = BambuPrinter(info, on_change=changes.append, client_factory=fake_mqtt)
    client = fake_mqtt.made[0]
    client.connected(0)
    client.message(a1_messages[0])
    client.message(b"not json")
    assert printer.state.state == "idle" and len(changes) == 1


def test_refused_login_and_dropped_connection(info, fake_mqtt, caplog):
    printer = BambuPrinter(info, client_factory=fake_mqtt)
    client = fake_mqtt.made[0]
    with caplog.at_level(logging.DEBUG):
        client.connected(5)
    assert printer.refused and not printer.connected
    client.connected(0)
    client.dropped()
    assert not printer.connected
    assert ("reconnect_delay_set", (), {"min_delay": 2, "max_delay": 60}) in client.calls
    assert "a1B2c3D4" not in caplog.text  # the access code never reaches the log
    assert "a1B2c3D4" not in repr(info)


# --- Ops API ------------------------------------------------------------------------------------------
class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body
        self.content = b"x" if body is not None else b""
        self.text = json.dumps(body) if body is not None else ""

    def json(self):
        return self._body


class FakeSession:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []

    def request(self, method, url, headers=None, timeout=None, json=None):
        self.calls.append((method, url, headers, json))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def api_with(*answers):
    session = FakeSession(answers)
    return OpsApi("https://ops.example.com/api/v1/", "tok-123", session=session, sleep=lambda s: None), session


def test_api_sends_the_bridge_header_and_reads_printers():
    api, session = api_with(FakeResponse(200, [{"id": 7, "code": "A1-01", "host": "h", "serial_no": "s",
                                                "access_code": "c0de1234"}]))
    printers = api.get_printers()
    assert printers[0].code == "A1-01" and printers[0].access_code == "c0de1234"
    method, url, headers, _ = session.calls[0]
    assert (method, url, headers["Authorization"]) == ("GET", "https://ops.example.com/api/v1/bridge/printers/",
                                                       "Bridge tok-123")


def test_api_retries_server_errors_and_network_failures_but_not_refusals():
    api, session = api_with(FakeResponse(502), requests.ConnectionError("down"), FakeResponse(200, {"applied": 1}))
    assert api.post_status([{"printer": 7}]) == 1
    assert len(session.calls) == 3
    api, session = api_with(FakeResponse(400, {"error": {"code": "validation_error"}}))
    with pytest.raises(ApiError):
        api.post_status([{"printer": 7}])
    assert len(session.calls) == 1
    api, _ = api_with(*[FakeResponse(503)] * 4)
    with pytest.raises(ConnectionError):
        api.get_printers()


def test_api_sends_at_most_50_reports_a_call():
    api, session = api_with(FakeResponse(200, {"applied": 50}), FakeResponse(200, {"applied": 10}))
    assert api.post_status([{"printer": i} for i in range(60)]) == 60
    assert [len(c[3]["reports"]) for c in session.calls] == [50, 10]


# --- config -------------------------------------------------------------------------------------------
def test_config_needs_url_and_token_and_https(tmp_path):
    with pytest.raises(config.ConfigError):
        config.load(env={})
    with pytest.raises(config.ConfigError, match="https"):
        config.load(env={"MSM_API_URL": "http://ops.example.com/api/v1", "MSM_BRIDGE_TOKEN": "t"})
    local = config.load(env={"MSM_API_URL": "http://localhost:8000/api/v1/", "MSM_BRIDGE_TOKEN": "secret-tok"})
    assert local.api_url == "http://localhost:8000/api/v1" and "secret-tok" not in repr(local)
    file = tmp_path / "bridge.toml"
    file.write_text('api_url = "https://ops.example.com/api/v1"\nbridge_token = "t2"\npush_seconds = 5\n')
    cfg = config.load(file, env={})
    assert (cfg.token, cfg.push_seconds) == ("t2", 5.0)
    with pytest.raises(config.ConfigError):
        config.load(file, env={"MSM_PUSH_SECONDS": "0"})


# --- FTPS ---------------------------------------------------------------------------------------------
class FakeFtp:
    def __init__(self, files, refuse_login=False):
        self.files, self.refuse_login, self.asked = files, refuse_login, []

    def connect(self, host, port, timeout=None):
        assert port == 990

    def login(self, user, password):
        import ftplib

        if self.refuse_login:
            raise ftplib.error_perm("530 Login incorrect")

    def prot_p(self):
        pass

    def retrbinary(self, cmd, callback):
        import ftplib

        path = cmd.split(" ", 1)[1]
        self.asked.append(path)
        if path not in self.files:
            raise ftplib.error_perm("550 not found")
        callback(self.files[path])

    def quit(self):
        pass


def test_fetch_tries_each_path_and_survives_a_refused_login():
    ftp = FakeFtp({"/cache/dino plate.3mf": b"3MF"})
    data = fetch_3mf("h", "code", candidate_paths("dino plate", ""), ftp_factory=lambda: ftp)
    assert data == b"3MF" and ftp.asked == ["/dino plate.3mf", "/cache/dino plate.3mf"]
    assert fetch_3mf("h", "code", ["/x.3mf"], ftp_factory=lambda: FakeFtp({}, refuse_login=True)) is None
    assert fetch_3mf("h", "code", ["/x.3mf"], ftp_factory=lambda: FakeFtp({})) is None
    assert candidate_paths("", "sub/job.3mf")[0] == "/sub/job.3mf"


def test_fetch_keeps_a_whole_file_when_the_tls_close_fails_and_survives_eof():
    import ftplib

    from conftest import make_3mf

    good = make_3mf()

    class CloseFails(FakeFtp):
        def retrbinary(self, cmd, callback):
            callback(good)
            raise OSError("TLS close failed")

    assert fetch_3mf("h", "c", ["/a.3mf"], ftp_factory=lambda: CloseFails({})) == good

    class Eof(FakeFtp):
        def login(self, user, password):
            raise EOFError()

    assert fetch_3mf("h", "c", ["/a.3mf"], ftp_factory=lambda: Eof({})) is None

    class Partial(FakeFtp):
        def retrbinary(self, cmd, callback):
            callback(good[:20])
            raise ftplib.error_temp("426 broken")

    assert fetch_3mf("h", "c", ["/a.3mf"], ftp_factory=lambda: Partial({})) is None


def test_odd_zip_files_give_no_estimate():
    import io
    import zipfile

    from msm_bridge.slice_info import read_estimate

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("Metadata/slice_info.config", "<config>" + "x" * 1000 + "</config>")
    data = bytearray(buf.getvalue())
    data[60:70] = b"\x00" * 10  # corrupt the compressed bytes
    assert read_estimate(bytes(data)) is None

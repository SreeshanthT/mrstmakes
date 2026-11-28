from conftest import make_3mf

from msm_bridge.api import ApiError, PrinterInfo
from msm_bridge.cli import check
from msm_bridge.runner import Runner


class FakeApi:
    def __init__(self, printers):
        self.printers = printers
        self.posts = []
        self.fail = None

    def get_printers(self):
        return list(self.printers)

    def post_status(self, reports):
        if self.fail:
            raise self.fail
        self.posts.append(reports)
        return len(reports)


class FakePrinter:
    """A printer session without MQTT; tests feed it messages."""

    def __init__(self, info, on_change=None):
        import threading

        from msm_bridge.state import PrinterState

        self.info, self.on_change = info, on_change or (lambda p: None)
        self.state = PrinterState(info.id)
        self.lock = threading.Lock()
        self.started = self.stopped = False
        self.connected = True
        self.refused = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def feed(self, payload):
        if self.state.merge(payload):
            self.on_change(self)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def info(pid, code="A1-01", host="10.0.0.1", access="c0de1234"):
    return PrinterInfo(id=pid, code=code, host=host, serial_no=f"S{pid}", access_code=access)


def make(printers, **kw):
    api, clock = FakeApi(printers), Clock()
    runner = Runner(api, push_seconds=10, refresh_seconds=300, printer_factory=FakePrinter,
                    fetcher=kw.pop("fetcher", lambda *a: None), clock=clock)
    return runner, api, clock


def test_printer_list_starts_stops_and_restarts_sessions():
    runner, api, clock = make([info(1), info(2, "A1-02"), info(3, "A1-03", access=None)])
    runner.refresh()
    assert set(runner.printers) == {1, 2}  # no code, no session
    first = runner.printers[1]
    api.printers = [info(1, host="10.0.0.9")]
    runner.refresh()
    assert first.stopped and runner.printers[1] is not first and 2 not in runner.printers


def test_a_change_is_pushed_at_once_and_a_heartbeat_follows():
    runner, api, clock = make([info(1)])
    runner.refresh()
    runner.tick()
    assert api.posts == []  # nothing heard from the printer yet
    runner.printers[1].feed({"print": {"gcode_state": "RUNNING", "mc_percent": 10}})
    clock.now += 2
    runner.tick()
    assert api.posts[-1][0]["progress_pct"] == 10
    count = len(api.posts)
    clock.now += 2
    runner.tick()
    assert len(api.posts) == count  # unchanged, heartbeat not due
    clock.now += 10
    runner.tick()
    assert len(api.posts) == count + 1  # heartbeat keeps the printer "online"


def test_api_outage_keeps_only_the_newest_state():
    runner, api, clock = make([info(1)])
    runner.refresh()
    printer = runner.printers[1]
    api.fail = ConnectionError("down")
    for pct in (10, 20, 30):
        printer.feed({"print": {"gcode_state": "RUNNING", "mc_percent": pct}})
        clock.now += 2
        runner.tick()
    api.fail = None
    clock.now += 2
    runner.tick()
    assert [r[0]["progress_pct"] for r in api.posts] == [30]


def test_a_refused_post_is_logged_not_fatal():
    runner, api, clock = make([info(1)])
    runner.refresh()
    runner.printers[1].feed({"print": {"gcode_state": "IDLE"}})
    api.fail = ApiError("400")
    clock.now += 2
    runner.tick()  # does not raise


def test_new_job_gets_its_estimate_from_the_3mf():
    asked = []

    def fetcher(host, code, paths):
        asked.append((host, code, paths))
        return make_3mf()

    runner, api, clock = make([info(1)], fetcher=fetcher)
    runner.refresh()
    printer = runner.printers[1]
    printer.state.merge({"print": {"gcode_state": "PREPARE", "subtask_name": "dino",
                                   "gcode_file": "/data/Metadata/plate_1.gcode"}})
    runner.load_estimate(printer)
    assert asked[0][:2] == ("10.0.0.1", "c0de1234")
    clock.now += 2
    runner.tick()
    report = api.posts[-1][0]
    assert (report["estimate_minutes"], report["estimate_grams"]) == (121, {"1": "88.52", "3": "2.85"})
    assert [o["name"] for o in report["objects"]] == ["DINO-01_Head", "DINO-01_Leg", "DINO-01_Leg"]
    assert report["skipped_objects"] == ["103"]


def test_estimate_for_an_old_job_is_dropped():
    runner, api, clock = make([info(1)])
    runner.refresh()
    printer = runner.printers[1]
    printer.state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "a", "gcode_file": "a.3mf"}})

    def fetcher(*args):
        printer.state.merge({"print": {"subtask_name": "b", "gcode_file": "b.3mf"}})  # job changed meanwhile
        return make_3mf()

    runner.fetcher = fetcher
    runner.load_estimate(printer)
    assert printer.state.estimate_minutes is None


def test_check_reports_each_printer():
    lines = []

    class Api(FakeApi):
        pass

    def factory(i, on_change=None):
        p = FakePrinter(i, on_change)
        p.connected, p.refused = (i.id == 1), (i.id == 2)
        return p

    code = check(Api([info(1), info(2, "A1-02"), info(3, "A1-03", access=None)]), wait=0, printer_factory=factory,
                 out=lines.append)
    assert code == 1
    assert lines[0].startswith("API: ok")
    assert any("A1-01" in l and "connected" in l for l in lines)
    assert any("A1-02" in l and "refused" in l for l in lines)
    assert any("A1-03" in l and "access code" in l for l in lines)

    class Down(FakeApi):
        def get_printers(self):
            raise ConnectionError("down")

    assert check(Down([]), out=lines.append) == 1


def test_no_heartbeat_for_a_printer_that_dropped_off():
    runner, api, clock = make([info(1), info(2, "A1-02")])
    runner.refresh()
    for p in runner.printers.values():
        p.feed({"print": {"gcode_state": "RUNNING", "mc_percent": 37}})
    clock.now += 2
    runner.tick()
    runner.printers[1].connected = False
    clock.now += 11
    runner.tick()
    assert [r["printer"] for r in api.posts[-1]] == [2]


def test_one_refused_report_does_not_block_the_others():
    runner, api, clock = make([info(1), info(2, "A1-02")])
    runner.refresh()
    for p in runner.printers.values():
        p.feed({"print": {"gcode_state": "IDLE"}})
    refreshed = []
    real_refresh = runner.refresh

    def refresh():
        refreshed.append(True)
        real_refresh()

    runner.refresh = refresh

    def post_status(reports):
        if len(reports) > 1 or reports[0]["printer"] == 2:
            raise ApiError("400 printer 2 is not an active LAN printer")
        api.posts.append(reports)
        return 1

    api.post_status = post_status
    clock.now += 2
    runner.tick()
    assert refreshed and [r[0]["printer"] for r in api.posts] == [1]
    assert not runner.printers[2].state.changed  # not resent every tick


def test_a_change_inside_the_push_gap_is_sent_soon():
    runner, api, clock = make([info(1)])
    runner.refresh()
    printer = runner.printers[1]
    printer.feed({"print": {"gcode_state": "RUNNING"}})
    clock.now += 2
    runner.tick()
    printer.feed({"print": {"gcode_state": "FAILED"}})
    clock.now += 0.3
    runner.tick()  # inside the gap: not sent yet
    assert runner.next_wait() <= 0.7 + 1e-9
    clock.now += 0.8
    runner.tick()
    assert api.posts[-1][0]["state"] == "failed"


def test_a_crashing_estimate_is_not_retried_for_the_same_job():
    calls = []

    def fetcher(*args):
        calls.append(args)
        raise EOFError("server closed")

    runner, api, clock = make([info(1)], fetcher=fetcher)
    runner.refresh()
    printer = runner.printers[1]
    printer.state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "a", "gcode_file": "a.3mf"}})
    runner.load_estimate(printer)
    assert not printer.state.needs_estimate() and len(calls) == 1
    assert runner._fetching == set()


def test_the_estimate_report_is_newer_than_the_last_one():
    from msm_bridge.state import PrinterState

    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "a"}})
    before = state.updated_at
    state.set_estimate(10, {"1": 5.0})
    assert state.updated_at > before

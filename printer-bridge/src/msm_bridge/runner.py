"""The main loop: keep one session per printer from the Ops core's list, fetch each new job's estimate,
and push the printers' state (at once on a change, and as a heartbeat every few seconds)."""
from __future__ import annotations

import logging
import threading
import time

from .api import ApiError, OpsApi
from .bambu import BambuPrinter
from .ftps import candidate_paths, fetch_3mf
from .slice_info import plate_from_gcode_file, read_estimate

log = logging.getLogger("msm_bridge.runner")
MIN_PUSH_GAP = 1.0  # seconds between pushes, however fast printers change


class Runner:
    def __init__(self, api: OpsApi, push_seconds: float = 10, refresh_seconds: float = 300,
                 printer_factory=BambuPrinter, fetcher=fetch_3mf, clock=time.monotonic):
        self.api = api
        self.push_seconds = push_seconds
        self.refresh_seconds = refresh_seconds
        self.printer_factory = printer_factory
        self.fetcher = fetcher
        self.clock = clock
        self.printers: dict[int, BambuPrinter] = {}
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self._last_push = float("-inf")
        self._last_heartbeat = float("-inf")
        self._last_refresh = float("-inf")
        self._fetching: set[int] = set()

    # --- printer list ---------------------------------------------------------------------------
    def refresh(self):
        try:
            wanted = {p.id: p for p in self.api.get_printers()}
        except (ConnectionError, ApiError) as exc:
            log.warning("Could not read the printer list: %s", exc)
            return
        for pid in list(self.printers):
            current = self.printers[pid]
            new = wanted.get(pid)
            if new is None or (new.host, new.serial_no, new.access_code) != (
                    current.info.host, current.info.serial_no, current.info.access_code):
                log.info("Stopping %s (%s)", current.info.code, "removed" if new is None else "settings changed")
                current.stop()
                del self.printers[pid]
        for pid, info in wanted.items():
            if pid in self.printers:
                continue
            if not info.access_code:
                log.warning("%s has no readable access code; enter it again in the panel", info.code)
                continue
            printer = self.printer_factory(info, on_change=self._changed)
            self.printers[pid] = printer
            printer.start()
        self._last_refresh = self.clock()

    # --- changes and estimates ------------------------------------------------------------------
    def _changed(self, printer: BambuPrinter):
        if printer.state.needs_estimate() and printer.info.id not in self._fetching:
            self._fetching.add(printer.info.id)
            threading.Thread(target=self.load_estimate, args=(printer,), daemon=True).start()
        self.wake.set()

    def load_estimate(self, printer: BambuPrinter):
        try:
            with printer.lock:
                job = printer.state.job_key()
                name, gcode_file = printer.state.raw.get("subtask_name") or "", printer.state.raw.get("gcode_file") or ""
            try:
                data = self.fetcher(printer.info.host, printer.info.access_code, candidate_paths(name, gcode_file))
                estimate = read_estimate(data, plate_from_gcode_file(gcode_file)) if data else None
            except Exception as exc:  # noqa: BLE001 - best effort: never retry the same job in a loop
                log.info("Reading the slicer estimate for %s failed: %s", printer.info.code, exc.__class__.__name__)
                estimate = None
            with printer.lock:
                if printer.state.job_key() != job:
                    return  # another job started meanwhile
                printer.state.set_estimate(estimate.minutes if estimate else None, estimate.grams if estimate else {},
                                           estimate.objects if estimate else [])
            if estimate is None:
                log.info("No slicer estimate for %s job %r (filament is then entered by hand)", printer.info.code, name)
        finally:
            self._fetching.discard(printer.info.id)
            self.wake.set()

    # --- pushing --------------------------------------------------------------------------------
    def push(self, force: bool = False) -> bool:
        now = self.clock()
        reports, pushed = [], []
        for printer in self.printers.values():
            with printer.lock:
                if printer.state.updated_at is None:
                    continue  # nothing heard yet
                if not printer.connected:
                    # no heartbeat for a printer we cannot reach: the panel shows it offline after 60 s
                    continue
                if force or printer.state.changed:
                    reports.append(printer.state.to_report())
                    pushed.append(printer)
        if not reports:
            return False
        try:
            self.api.post_status(reports)
        except ConnectionError as exc:
            # keep only the newest state: it is reported again on the next push
            log.warning("Could not send printer status: %s", exc)
            return False
        except ApiError as exc:
            # one bad report refuses the whole batch: read the printer list again (a printer may have
            # been removed), then send each printer on its own so the others still get through
            log.warning("The API refused the printer status: %s", exc)
            self.refresh()
            pushed = self._push_one_by_one(pushed)
        for printer in pushed:
            with printer.lock:
                printer.state.changed = False
        self._last_push = now
        return True

    def _push_one_by_one(self, printers):
        done = []
        for printer in printers:
            if self.printers.get(printer.info.id) is not printer:
                continue  # removed by the refresh
            with printer.lock:
                report = printer.state.to_report()
            try:
                self.api.post_status([report])
            except ConnectionError as exc:
                log.warning("Could not send printer status: %s", exc)
                break
            except ApiError as exc:
                # not retried: the same report would be refused again (fix the cause, e.g. the PC clock)
                log.error("The API refused the status of %s: %s", printer.info.code, exc)
            done.append(printer)
        return done

    def next_wait(self) -> float:
        """How long the loop may sleep: less than a second when a change is waiting for the push gap."""
        waiting = any(p.state.changed and p.connected for p in self.printers.values())
        if waiting:
            return max(0.05, MIN_PUSH_GAP - (self.clock() - self._last_push))
        return min(self.push_seconds, MIN_PUSH_GAP * 5)

    def tick(self):
        """One pass of the loop; run() calls it until stopped."""
        now = self.clock()
        if now - self._last_refresh >= self.refresh_seconds:
            self.refresh()
        heartbeat = now - self._last_heartbeat >= self.push_seconds
        if heartbeat or now - self._last_push >= MIN_PUSH_GAP:
            if self.push(force=heartbeat) and heartbeat:
                self._last_heartbeat = now

    def run(self):
        log.info("Printer bridge started")
        try:
            while not self.stopping.is_set():
                self.tick()
                self.wake.wait(timeout=self.next_wait())
                self.wake.clear()
        finally:
            for printer in self.printers.values():
                printer.stop()
            log.info("Printer bridge stopped")

    def stop(self):
        self.stopping.set()
        self.wake.set()

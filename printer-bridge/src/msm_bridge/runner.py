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
            data = self.fetcher(printer.info.host, printer.info.access_code, candidate_paths(name, gcode_file))
            estimate = read_estimate(data, plate_from_gcode_file(gcode_file)) if data else None
            with printer.lock:
                if printer.state.job_key() != job:
                    return  # another job started meanwhile
                printer.state.set_estimate(estimate.minutes if estimate else None, estimate.grams if estimate else {})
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
                if force or printer.state.changed:
                    reports.append(printer.state.to_report())
                    pushed.append(printer)
        if not reports:
            return False
        try:
            self.api.post_status(reports)
        except (ConnectionError, ApiError) as exc:
            # keep only the newest state: it is reported again on the next push
            log.warning("Could not send printer status: %s", exc)
            return False
        for printer in pushed:
            with printer.lock:
                printer.state.changed = False
        self._last_push = now
        return True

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
                self.wake.wait(timeout=min(self.push_seconds, MIN_PUSH_GAP * 5))
                self.wake.clear()
        finally:
            for printer in self.printers.values():
                printer.stop()
            log.info("Printer bridge stopped")

    def stop(self):
        self.stopping.set()
        self.wake.set()

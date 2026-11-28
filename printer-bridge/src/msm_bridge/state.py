"""One printer's state, built from Bambu reports. The A1 sends partial reports: each one carries only
the keys that changed, so they are merged into what is already known."""
from __future__ import annotations

from datetime import datetime, timezone

STATES = {
    "IDLE": "idle", "PREPARE": "preparing", "SLICING": "preparing", "INIT": "preparing",
    "RUNNING": "printing", "PAUSE": "paused", "FINISH": "finished", "FAILED": "failed",
}
ACTIVE = {"preparing", "printing", "paused"}
ENDED = {"idle", "finished", "failed"}


def _num(value, cast=float):
    try:
        return cast(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


class PrinterState:
    def __init__(self, printer_id: int):
        self.printer_id = printer_id
        self.raw: dict = {}
        self.estimate_minutes: int | None = None
        self.estimate_grams: dict[str, float] = {}
        self.objects: list[dict] = []  # the plate's objects from the sliced file, for this job
        self._estimate_job: tuple | None = None
        self.skipped: list[str] = []  # object ids skipped on the printer ("skip object"), for this job
        self._skip_job: tuple | None = None
        self.changed = False
        self.updated_at: datetime | None = None

    def merge(self, message: dict) -> bool:
        """Merge one MQTT message. Returns True when anything that is reported changed."""
        part = message.get("print") if isinstance(message, dict) else None
        if not isinstance(part, dict):
            return False
        before = self.report_fields()
        old_job, old_state = self.job_key(), self.state
        self.raw.update({k: v for k, v in part.items() if k != "command"})
        self.updated_at = datetime.now(timezone.utc)
        if old_state in ENDED and self.state in ACTIVE:
            # a new print, perhaps of the same file: read its plate again and forget the last skips
            self._estimate_job, self._skip_job, self.skipped = None, None, []
        if self.job_key() != self._estimate_job:
            self.estimate_minutes, self.estimate_grams, self.objects = None, {}, []
        new_job = self.job_key() != old_job
        if "s_obj" in part and not (new_job and old_job is not None and part.get("s_obj")):
            # the skipped object ids (to be confirmed on a real A1, #105); a list that comes with a switch to
            # another job is the last print's, still held by the printer (at start-up it is the current one's)
            self.skipped = _ids(part.get("s_obj"))
            self._skip_job = self.job_key()
        elif self.job_key() != self._skip_job:
            self.skipped = []
        if self.report_fields() != before:
            self.changed = True
        return self.changed

    @property
    def state(self) -> str:
        return STATES.get(str(self.raw.get("gcode_state", "")).upper(), "unknown")

    def job_key(self) -> tuple | None:
        """Identifies the current job; a new key means a new print."""
        name, file = self.raw.get("subtask_name") or "", self.raw.get("gcode_file") or ""
        if not (name or file):
            return None
        return name, file, str(self.raw.get("job_id") or self.raw.get("task_id") or "")

    def needs_estimate(self) -> bool:
        return self.state in ACTIVE and self.job_key() is not None and self._estimate_job != self.job_key()

    def set_estimate(self, minutes: int | None, grams: dict[str, float], objects: list[dict] | None = None):
        self._estimate_job = self.job_key()
        self.estimate_minutes, self.estimate_grams = minutes, dict(grams)
        self.objects = list(objects or [])
        self.updated_at = datetime.now(timezone.utc)  # newer than the stored report, so the API applies it
        self.changed = True

    def report_fields(self) -> dict:
        r = self.raw
        error = _num(r.get("print_error"), int)
        return {
            "state": self.state,
            "job_name": str(r.get("subtask_name") or "")[:255],
            "job_file": str(r.get("gcode_file") or "")[:255],
            "progress_pct": min(100, max(0, p)) if (p := _num(r.get("mc_percent"), int)) is not None else None,
            "layer": _num(r.get("layer_num"), int),
            "total_layers": _num(r.get("total_layer_num"), int),
            "remaining_min": max(0, m) if (m := _num(r.get("mc_remaining_time"), int)) is not None else None,
            "nozzle_temp": _round(r.get("nozzle_temper")),
            "bed_temp": _round(r.get("bed_temper")),
            "error_code": f"{error:08X}" if error else "",
            "estimate_minutes": self.estimate_minutes,
            "estimate_grams": {k: f"{v:.2f}" for k, v in self.estimate_grams.items()},
            # null until the sliced file was read for this job; [] when it was read and holds no objects
            "objects": ([{"id": o["id"], "name": o["name"]} for o in self.objects]
                        if self.job_key() is not None and self._estimate_job == self.job_key() else None),
            "skipped_objects": self.skipped_ids(),
        }

    def skipped_ids(self) -> list[str]:
        """Skipped on the printer, plus objects already marked skipped in the sliced file."""
        ids = list(self.skipped)
        for obj in self.objects:
            if obj.get("skipped") and obj["id"] and obj["id"] not in ids:
                ids.append(obj["id"])
        return ids[:500]  # the Ops core takes at most 500

    def to_report(self) -> dict:
        return {"printer": self.printer_id, "reported_at": (self.updated_at or datetime.now(timezone.utc)).isoformat(),
                **self.report_fields()}


def _ids(value) -> list[str]:
    if not isinstance(value, list):
        return []
    ids = []
    for v in value[:500]:
        if isinstance(v, (int, str)) and not isinstance(v, bool) and str(v)[:64] not in ids:
            ids.append(str(v)[:64])
    return ids


def _round(value):
    n = _num(value)
    return f"{n:.1f}" if n is not None else None

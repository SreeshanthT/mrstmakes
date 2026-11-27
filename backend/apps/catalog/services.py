"""Catalog rules that are more than plain edits."""
from apps.core import audit

CONNECTION_FIELDS = ("connection", "host", "serial_no")


def connection_snapshot(printer) -> dict:
    """What the audit log keeps about a printer's LAN connection: never the access code itself."""
    return {**{f: getattr(printer, f) for f in CONNECTION_FIELDS}, "access_code_set": bool(printer.access_code_enc)}


def audit_connection_change(*, actor, printer, before: dict | None):
    """One audit row when a printer's connection, host, serial or access code changed (or on create
    with a connection). The code is recorded only as set or not set, plus whether it was replaced."""
    after = connection_snapshot(printer)
    code_replaced = before is not None and before.get("_code") != printer.access_code_enc and after["access_code_set"]
    old = {k: v for k, v in (before or {}).items() if not k.startswith("_")}
    changed = [k for k in after if old.get(k) != after[k]]
    if not changed and not code_replaced:
        return
    if before is None and after["connection"] == "none" and not after["access_code_set"]:
        return  # a new printer without a connection: nothing to record
    audit.log(actor, "update" if before is not None else "create", "catalog_printer", printer.pk,
              {k: old.get(k) for k in changed},
              {**{k: after[k] for k in changed}, "access_code_replaced": code_replaced, "what": "connection"})

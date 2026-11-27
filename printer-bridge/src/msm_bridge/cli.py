"""`msm-bridge run` keeps the printers connected; `msm-bridge check` tests the API and each printer once."""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import signal
import sys
import time

from . import __version__, config
from .api import ApiError, OpsApi
from .bambu import BambuPrinter
from .runner import Runner


def setup_logging(verbose: bool, log_file: str = ""):
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        handlers.append(logging.handlers.RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=5,
                                                             encoding="utf-8"))
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers, force=True,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("paho").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def check(api: OpsApi, wait: float = 10, printer_factory=BambuPrinter, out=print) -> int:
    """0 when the API answers and every printer connected, else 1."""
    try:
        printers = api.get_printers()
    except (ConnectionError, ApiError) as exc:
        out(f"API: FAILED ({exc})")
        return 1
    out(f"API: ok, {len(printers)} connected printer(s) listed")
    ok = True
    sessions = []
    for info in printers:
        if not info.access_code:
            out(f"{info.code}: no readable access code, enter it again in the panel")
            ok = False
            continue
        printer = printer_factory(info)
        printer.start()
        sessions.append(printer)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline and not all(p.connected or p.refused for p in sessions):
        time.sleep(0.2)
    for p in sessions:
        if p.connected:
            out(f"{p.info.code} ({p.info.host}): connected, state {p.state.state}")
        elif p.refused:
            out(f"{p.info.code} ({p.info.host}): login refused - check the access code, LAN mode and Developer mode")
            ok = False
        else:
            out(f"{p.info.code} ({p.info.host}): no answer - check the IP address and that the printer is on")
            ok = False
        p.stop()
    return 0 if ok else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="msm-bridge", description="Mr. ST Makes printer bridge")
    parser.add_argument("command", choices=["run", "check"])
    parser.add_argument("--config", help="path to bridge.toml (default: ./bridge.toml or the environment)")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=f"msm-bridge {__version__}")
    args = parser.parse_args(argv)
    try:
        cfg = config.load(args.config)
    except config.ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2
    setup_logging(args.verbose, cfg.log_file)
    api = OpsApi(cfg.api_url, cfg.token)
    if args.command == "check":
        return check(api)
    runner = Runner(api, push_seconds=cfg.push_seconds, refresh_seconds=cfg.refresh_seconds)
    signal.signal(signal.SIGINT, lambda *_: runner.stop())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: runner.stop())
    runner.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())

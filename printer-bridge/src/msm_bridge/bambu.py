"""One Bambu Lab printer on the LAN: MQTT over TLS (port 8883, user bblp, password = access code).

Reports arrive on device/<serial>/report. On connect a "pushall" asks for the full state, because
later reports carry only what changed. paho-mqtt's own network thread reconnects with backoff.
"""
from __future__ import annotations

import json
import logging
import threading
from typing import Callable

from .ftps import lan_context
from .state import PrinterState

log = logging.getLogger("msm_bridge.bambu")

PORT = 8883
USER = "bblp"
PUSHALL = {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
# paho reason codes meaning "bad user name or password" / "not authorised"
REFUSED = {4, 5, 134, 135}


def _paho_client(client_id: str):
    import paho.mqtt.client as mqtt

    return mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id=client_id,
                       protocol=mqtt.MQTTv311)


class BambuPrinter:
    def __init__(self, info, on_change: Callable[["BambuPrinter"], None] | None = None,
                 client_factory=_paho_client):
        self.info = info
        self.state = PrinterState(info.id)
        self.on_change = on_change or (lambda printer: None)
        self.connected = False
        self.refused = False  # the printer turned the login down: wrong access code or LAN mode off
        self.lock = threading.Lock()
        self._client = client_factory(f"msm-bridge-{info.serial_no}")
        self._client.username_pw_set(USER, info.access_code or "")
        self._client.tls_set_context(lan_context())
        self._client.tls_insecure_set(True)  # self-signed printer certificate (LAN only)
        self._client.reconnect_delay_set(min_delay=2, max_delay=60)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    @property
    def report_topic(self) -> str:
        return f"device/{self.info.serial_no}/report"

    @property
    def request_topic(self) -> str:
        return f"device/{self.info.serial_no}/request"

    def start(self):
        log.info("Connecting to %s at %s", self.info.code, self.info.host)
        self._client.connect_async(self.info.host, PORT, keepalive=30)
        self._client.loop_start()

    def stop(self):
        try:
            self._client.disconnect()
        finally:
            self._client.loop_stop()
        self.connected = False

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        code = getattr(reason_code, "value", reason_code)
        if getattr(reason_code, "is_failure", code != 0):
            self.connected = False
            self.refused = code in REFUSED
            log.warning("%s refused the connection (%s)%s", self.info.code, reason_code,
                        ": check the access code and that LAN mode is on" if self.refused else "")
            return
        self.connected, self.refused = True, False
        log.info("Connected to %s", self.info.code)
        client.subscribe(self.report_topic)
        client.publish(self.request_topic, json.dumps(PUSHALL))

    def _on_disconnect(self, client, userdata, flags=None, reason_code=None, properties=None):
        if self.connected:
            log.warning("Lost %s (%s); reconnecting", self.info.code, reason_code)
        self.connected = False

    def _on_message(self, client, userdata, message):
        try:
            payload = json.loads(message.payload)
        except (ValueError, UnicodeDecodeError):
            log.debug("Ignored a message from %s that is not JSON", self.info.code)
            return
        with self.lock:
            changed = self.state.merge(payload)
        if changed:
            self.on_change(self)

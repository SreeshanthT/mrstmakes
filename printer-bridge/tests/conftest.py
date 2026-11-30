import io
import json
import zipfile
from pathlib import Path

import pytest

from msm_bridge.api import PrinterInfo

DATA = Path(__file__).parent / "data"

SLICE_INFO = """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <header><header_item key="X-BBL-Client-Type" value="slicer"/></header>
  <plate>
    <metadata key="index" value="1"/>
    <metadata key="prediction" value="7260"/>
    <metadata key="weight" value="91.37"/>
    <filament id="1" tray_info_idx="GFA00" type="PLA" color="#FFFFFF" used_m="29.6" used_g="88.52"/>
    <filament id="3" tray_info_idx="GFA00" type="PLA" color="#000000" used_m="0.9" used_g="2.85"/>
    <object identify_id="101" name="DINO-01_Head" skipped="false"/>
    <object identify_id="102" name="DINO-01_Leg" skipped="false"/>
    <object identify_id="103" name="DINO-01_Leg" skipped="true"/>
  </plate>
  <plate>
    <metadata key="index" value="2"/>
    <metadata key="prediction" value="1800"/>
    <filament id="2" type="PLA" color="#FF0000" used_g="20.00"/>
    <object identify_id="201" name="Keychain.stl" skipped="false"/>
  </plate>
</config>
"""


def make_3mf(slice_info: str | None = SLICE_INFO) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
        if slice_info is not None:
            z.writestr("Metadata/slice_info.config", slice_info)
    return buf.getvalue()


@pytest.fixture
def a1_messages():
    """Recorded-shape A1 reports: a full pushall answer, then partial updates through one print."""
    return json.loads((DATA / "a1_reports.json").read_text(encoding="utf-8"))


@pytest.fixture
def info():
    return PrinterInfo(id=7, code="A1-01", host="192.168.1.40", serial_no="03919C123456789",
                       access_code="a1B2c3D4", model="A1")


class FakeMessage:
    def __init__(self, payload):
        self.payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.topic = "device/x/report"


class FakeMqttClient:
    """Stands in for paho's Client: records calls; tests fire the callbacks by hand."""

    def __init__(self, client_id=""):
        self.client_id = client_id
        self.calls = []
        self.on_connect = self.on_disconnect = self.on_message = None

    def __getattr__(self, name):
        def record(*args, **kwargs):
            self.calls.append((name, args, kwargs))
        return record

    def connected(self, rc=0):
        self.on_connect(self, None, {}, rc, None)

    def message(self, payload):
        self.on_message(self, None, FakeMessage(payload))

    def dropped(self):
        self.on_disconnect(self, None, {}, 7, None)


@pytest.fixture
def fake_mqtt():
    made = []

    def factory(client_id):
        client = FakeMqttClient(client_id)
        made.append(client)
        return client

    factory.made = made
    return factory

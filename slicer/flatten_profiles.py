"""Flatten OrcaSlicer system presets into self-contained JSON profiles.

The CLI does not resolve a preset's ``inherits`` chain, so each profile we pass
with ``--load-settings`` / ``--load-filaments`` must carry every key itself.

Run inside the slicer image (the presets ship with OrcaSlicer):

    docker run --rm -v "$PWD/slicer/profiles:/out" --entrypoint python3 msm-slicer \
        /opt/flatten_profiles.py /out
"""

import json
import sys
from pathlib import Path

VENDOR = Path("/opt/orca/resources/profiles/BBL")

# (output file, preset folder, preset name, overrides)
PROFILES = [
    ("machine_a1_0.4.json", "machine", "Bambu Lab A1 0.4 nozzle", {}),
    ("filament_pla.json", "filament", "Bambu PLA Basic @BBL A1", {}),
    (
        "process_lithophane.json",
        "process",
        "0.12mm Fine @BBL A1",
        {
            # Lithophanes must be solid: light passes through plastic, not air.
            "sparse_infill_density": "100%",
            "sparse_infill_pattern": "zig-zag",
            "enable_support": "0",
            "brim_type": "outer_only",
            "brim_width": "5",
            "name": "MSM lithophane 0.12mm @A1",
        },
    ),
    # honeycomb wall art: the preset has no brim_type (the slicer would pick one); the guide wants none
    ("process_standard_0.20.json", "process", "0.20mm Standard @BBL A1", {"brim_type": "no_brim"}),
    ("filament_pla_matte.json", "filament", "Bambu PLA Matte @BBL A1", {}),
]


def index(folder: Path) -> dict:
    by_name = {}
    for path in folder.rglob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        if isinstance(data, dict) and "name" in data:
            by_name[data["name"]] = data
    return by_name


def resolve(name: str, presets: dict) -> dict:
    data = presets[name]
    parent = data.get("inherits")
    merged = resolve(parent, presets) if parent else {}
    merged.update(data)
    return merged


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache = {}
    for filename, folder, name, overrides in PROFILES:
        presets = cache.setdefault(folder, index(VENDOR / folder))
        flat = resolve(name, presets)
        flat.pop("inherits", None)
        flat.pop("base_id", None)
        flat.update(overrides)
        # The CLI takes a printer's "system name" from `inherits` unless it is marked as a system
        # preset. The machine profile is the system preset unchanged, so it keeps "system";
        # the others carry our overrides and are user presets.
        if folder == "machine":
            flat["from"] = "system"
        else:
            flat["from"] = "User"
            flat["is_custom_defined"] = "1"
        if folder in ("filament", "process"):
            # the CLI refuses a process (error -17) unless it names the printer explicitly
            flat["compatible_printers"] = [PROFILES[0][2]]
            flat["compatible_printers_condition"] = ""
        (out / filename).write_text(json.dumps(flat, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"{filename}: {len(flat)} keys from {name!r}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/opt/profiles")

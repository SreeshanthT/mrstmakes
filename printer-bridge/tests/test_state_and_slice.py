from conftest import SLICE_INFO, make_3mf

from msm_bridge.slice_info import plate_from_gcode_file, read_estimate
from msm_bridge.state import PrinterState


def test_partial_reports_merge_through_a_whole_print(a1_messages):
    state = PrinterState(7)
    seen = []
    for message in a1_messages:
        if state.merge(message):
            seen.append(state.report_fields())
            state.changed = False
    assert [r["state"] for r in seen] == ["idle", "preparing", "preparing", "printing", "finished"]
    printing = seen[3]
    assert (printing["progress_pct"], printing["remaining_min"], printing["layer"], printing["total_layers"]) == (
        42, 61, 88, 210)
    assert (printing["nozzle_temp"], printing["bed_temp"]) == ("219.6", "64.9")  # kept from an earlier report
    assert (printing["job_name"], printing["job_file"]) == ("dino plate", "dino plate.3mf")
    assert seen[-1]["progress_pct"] == 100


def test_a_message_that_changes_nothing_reported_is_not_a_change(a1_messages):
    state = PrinterState(7)
    for message in a1_messages[:4]:
        state.merge(message)
    state.changed = False
    assert state.merge(a1_messages[4]) is False  # only wifi_signal changed


def test_failed_job_and_error_code():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "FAILED", "print_error": 50348044, "mc_percent": 37}})
    fields = state.report_fields()
    assert (fields["state"], fields["error_code"], fields["progress_pct"]) == ("failed", "0300400C", 37)


def test_unknown_states_and_bad_numbers_are_safe():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "SOMETHING_NEW", "mc_percent": "n/a", "nozzle_temper": None}})
    fields = state.report_fields()
    assert (fields["state"], fields["progress_pct"], fields["nozzle_temp"]) == ("unknown", None, None)
    assert state.merge({"info": {"x": 1}}) is False


def test_estimate_belongs_to_one_job():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "dino", "gcode_file": "dino.3mf"}})
    assert state.needs_estimate()
    state.set_estimate(121, {"1": 88.52})
    assert not state.needs_estimate()
    assert state.to_report()["estimate_grams"] == {"1": "88.52"}
    state.merge({"print": {"subtask_name": "cube", "gcode_file": "cube.3mf"}})  # a new job
    assert state.report_fields()["estimate_minutes"] is None
    assert state.needs_estimate()


def test_report_has_the_api_shape():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "IDLE"}})
    report = state.to_report()
    assert report["printer"] == 7 and report["state"] == "idle" and "reported_at" in report


def test_slice_info_gives_time_and_grams_per_slot():
    estimate = read_estimate(make_3mf())
    assert estimate.minutes == 121
    assert estimate.grams == {"1": 88.52, "3": 2.85}
    second = read_estimate(make_3mf(), plate=2)
    assert (second.minutes, second.grams) == (30, {"2": 20.0})


def test_broken_or_missing_slice_info_gives_no_estimate():
    assert read_estimate(b"not a zip") is None
    assert read_estimate(make_3mf(None)) is None
    assert read_estimate(make_3mf("<config><plate>")) is None
    assert read_estimate(make_3mf(SLICE_INFO.replace("<plate>", "<other>").replace("</plate>", "</other>"))) is None


def test_plate_number_from_gcode_path():
    assert plate_from_gcode_file("/data/Metadata/plate_2.gcode") == 2
    assert plate_from_gcode_file("dino.3mf") is None


def test_slice_info_lists_the_objects_of_the_chosen_plate():
    first = read_estimate(make_3mf(), plate=1)
    assert first.objects == [{"id": "101", "name": "DINO-01_Head", "skipped": False},
                             {"id": "102", "name": "DINO-01_Leg", "skipped": False},
                             {"id": "103", "name": "DINO-01_Leg", "skipped": True}]
    assert read_estimate(make_3mf(), plate=2).objects == [{"id": "201", "name": "Keychain.stl", "skipped": False}]


def test_objects_alone_still_give_an_estimate_and_are_capped():
    many = "".join(f'<object identify_id="{i}" name="{"x" * 300}"/>' for i in range(600))
    estimate = read_estimate(make_3mf(f"<config><plate><metadata key=\"index\" value=\"1\"/>{many}</plate></config>"))
    assert (estimate.minutes, estimate.grams, len(estimate.objects)) == (None, {}, 500)
    assert len(estimate.objects[0]["name"]) == 255


def test_objects_and_skipped_ids_belong_to_one_job():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "dino", "gcode_file": "dino.3mf"}})
    estimate = read_estimate(make_3mf(), plate=1)
    state.set_estimate(estimate.minutes, estimate.grams, estimate.objects)
    report = state.to_report()
    assert report["objects"][0] == {"id": "101", "name": "DINO-01_Head"}
    assert report["skipped_objects"] == ["103"]  # marked skipped in the file
    state.merge({"print": {"s_obj": [102]}})  # skipped on the printer
    state.merge({"print": {"mc_percent": 50}})  # a partial report without s_obj keeps it
    assert state.report_fields()["skipped_objects"] == ["102", "103"]
    state.merge({"print": {"subtask_name": "cube", "gcode_file": "cube.3mf"}})  # a new job
    fields = state.report_fields()
    assert (fields["objects"], fields["skipped_objects"]) == (None, [])  # the new plate is not read yet


def test_bad_skipped_lists_are_ignored():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "d", "s_obj": "oops"}})
    assert state.report_fields()["skipped_objects"] == []
    state.merge({"print": {"s_obj": [1, True, None, "7"]}})
    assert state.report_fields()["skipped_objects"] == ["1", "7"]


def test_a_skipped_list_from_the_last_print_is_not_carried_over():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "a", "gcode_file": "a.3mf", "s_obj": [5]}})
    assert state.report_fields()["skipped_objects"] == ["5"]
    state.merge({"print": {"gcode_state": "FINISH"}})
    # the next job's first full report still carries the printer's old list
    state.merge({"print": {"gcode_state": "PREPARE", "subtask_name": "b", "gcode_file": "b.3mf", "s_obj": [5]}})
    assert state.report_fields()["skipped_objects"] == []
    state.merge({"print": {"s_obj": [8]}})
    assert state.report_fields()["skipped_objects"] == ["8"]


def test_printing_the_same_file_again_starts_fresh():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "dino", "gcode_file": "dino.3mf"}})
    estimate = read_estimate(make_3mf())
    state.set_estimate(estimate.minutes, estimate.grams, estimate.objects)
    state.merge({"print": {"s_obj": [102]}})
    state.merge({"print": {"gcode_state": "FINISH"}})
    state.merge({"print": {"gcode_state": "PREPARE"}})  # the same job key again
    fields = state.report_fields()
    assert (fields["skipped_objects"], fields["objects"]) == ([], None)
    assert state.needs_estimate()  # the plate is read again


def test_objects_are_null_until_the_file_is_read():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "dino", "gcode_file": "dino.3mf"}})
    assert state.report_fields()["objects"] is None
    state.set_estimate(None, {}, [])  # read, but nothing usable
    assert state.report_fields()["objects"] == []


def test_objects_are_not_guessed_for_an_unknown_plate():
    assert read_estimate(make_3mf()).objects == []  # two plates and none named: no objects
    assert read_estimate(make_3mf(), plate=9).objects == []  # asked for a plate that is not there
    assert read_estimate(make_3mf(), plate=1).objects[0]["name"] == "DINO-01_Head"


def test_skipped_ids_are_listed_once():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "d", "s_obj": [102, 102, "102"]}})
    assert state.report_fields()["skipped_objects"] == ["102"]


def test_skipped_ids_are_capped_for_the_ops_core():
    state = PrinterState(7)
    state.merge({"print": {"gcode_state": "RUNNING", "subtask_name": "d", "gcode_file": "d.3mf",
                           "s_obj": list(range(500))}})
    state.set_estimate(None, {}, [{"id": f"f{i}", "name": "x", "skipped": True} for i in range(10)])
    assert len(state.report_fields()["skipped_objects"]) == 500

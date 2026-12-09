import pathlib
import sys
import threading

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import civilian_features as cf

assert cf.surface_claim("The screen capture shows a terminal session.")
assert cf.surface_claim("Debian runs headless by default.")
assert cf.surface_claim("The desktop has no GUI windows.")
assert not cf.surface_claim("The lane is clear. Please walk.")

held = {"state": "held", "display": ":0",
        "resolution": "dimensions:    1024x768 pixels (321x241 millimeters)",
        "surface": "lxqt", "task_id": "task-test", "tls": True}
assert cf.surface_held(held)
assert not cf.surface_held({**held, "display": ":99"})
assert not cf.surface_held({**held, "surface": ""})
assert not cf.surface_held({**held, "state": "refused"})

desk = cf.CivilianDesk.__new__(cf.CivilianDesk)
desk.lock = threading.RLock()
desk._save = lambda: None
desk.operations = [{"id": "op-test", "gate": "unverified",
                    "state": "answered-unverified", "answer": ""}]

refused = desk.record_operation(
    "op-test", "The desktop is headless.",
    probe={"state": "refused", "code": "probe-unreachable"})
assert refused["state"] == "refused", refused
assert refused["refusal"] == "surface-claim-unprobed", refused
assert refused["surface_probe"]["code"] == "probe-unreachable", refused

desk.operations = [{"id": "op-test", "gate": "unverified",
                    "state": "answered-unverified", "answer": ""}]
attached = desk.record_operation(
    "op-test", "The screen capture shows the LXQt desktop.", probe=held)
assert attached["state"] == "answered-unverified", attached
assert attached["surface_probe"]["surface"] == "lxqt", attached
assert attached["surface_probe"]["display"] == ":0", attached

desk.operations = [{"id": "op-test", "gate": "unverified",
                    "state": "answered-unverified", "answer": ""}]
plain = desk.record_operation("op-test", "The lane is clear.")
assert "surface_probe" not in plain, plain

print("civilian surface gate ok")

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.cua_devkit.debian import Debian

payload = Debian().probe()
assert payload["state"] == "held", payload
assert payload["display"] == ":0", payload
assert "1024x768" in payload["resolution"], payload
assert payload["surface"] == "lxqt", payload
print("live surface probe ok", payload.get("driver_task"), payload["surface"])

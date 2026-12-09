import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import app_package
import app_store


def code_from(call) -> str:
    try:
        call()
    except app_package.Refused as error:
        return error.code
    return ""


spec = app_package.APPS["refusal"]
assert spec["kind"] == "window", spec
assert spec["launch"] == "/toast.html?window=refusal", spec
assert "refusal" in spec["pages"], spec
assert spec["body"] == "app-bodies/refusal.html", spec
assert app_store.publication_refusal("refusal") == "app-store-refusal-surface"
assert app_store.publication_refusal("store") == ""
store_source = (ROOT / "tools" / "app_store.py").read_text(encoding="utf-8")
assert "if publication_refusal(name):" in store_source

for request in (None, [], ["*"], ["all"], ["store", "refusal"]):
    assert code_from(lambda request=request: app_package.unsign(request)) ==         app_package.GLOBAL_UNSIGN_REFUSAL, request
assert hasattr(app_package.AppPackages, "publish")

page = (ROOT / "ui" / "toast.html").read_text(encoding="utf-8")
body = (ROOT / "ui" / "app-bodies" / "refusal.html").read_text(encoding="utf-8")
assert "id=\"refusal-panel\"" in body
assert "data-app-body=\"refusal\"" in body
assert "data-window=\"popit-settings-package\"" in page
for region in app_package.REGION_CONTRACT:
    assert f"data-region=\"{region}\"" in page, region

class UI:
    ui_root = ROOT / "ui"

files = []
for file in app_package.FILES["refusal"]:
    data = (ROOT / "ui" / file).read_bytes()
    files.append({"name": file, "digest": "blake3:" + app_package.blake3(data).hexdigest()})
proof = app_package.AppPackages.launch_proof(UI(), "refusal", files)
assert proof["ok"], proof
assert proof["panel"] and proof["mode"] == "refusal", proof

phone = (ROOT / "ui" / "phone.js").read_text(encoding="utf-8")
assert "refusal: { label: \"Refusal\"" in phone
assert "refusal: \"/toast.html?window=refusal\"" in phone
kit = (ROOT / "tools" / "ui_audit_kit.py").read_text(encoding="utf-8")
assert "\"refusal\": \"/toast.html?window=refusal&uiaudit=1&app=refusal\"" in kit
server = (ROOT / "toast.py").read_text(encoding="utf-8")
assert "\"refusal\": \"/toast.html?window=refusal&uiaudit=1&app=refusal\"" in server

script = (ROOT / "ui" / "toast.js").read_text(encoding="utf-8")
assert "bootRefusal" not in script
assert "popitRefusal.boot" in script
refusal_source = script[script.index("const popitRefusal"):script.index("window.popitRefusal = popitRefusal")]
assert "attach(\"refusal\"" in refusal_source
assert refusal_source.index("attach(\"refusal\"") < refusal_source.index("panel.hidden = false")
assert "#store-panel" not in refusal_source
assert "#store-table" not in refusal_source
assert "get(\"window\") === \"refusal\"" in script
print("refusal window ok: body present, store refusal named, global unsign refused")

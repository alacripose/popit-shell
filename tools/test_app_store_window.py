import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import app_package
import app_store

spec = app_package.APPS["store"]
assert spec["kind"] == "window", spec
assert spec["launch"] == "/toast.html?window=store", spec
assert spec["body"] == "app-bodies/store.html", spec
assert app_store.publication_refusal("store") == ""

script = (ROOT / "ui" / "toast.js").read_text(encoding="utf-8")
start = script.index("if (data.app === \"store\" || data.app === \"refusal\")")
end = script.index("if (data.app === \"archive\"", start)
floating = script[start:end]
assert "window.open(route" in floating
assert "\"popit-app-store\"" in floating
assert "popitStore.boot()" not in floating
assert "if (!opened)" in floating
assert "get(\"window\") === \"store\"" in script
store_source = script[script.index("const popitStore"):script.index("const popitRefusal")]
assert "get(\"window\") !== \"store\"" in store_source
assert "app-store-window-required" in store_source
assert store_source.index("get(\"window\") !== \"store\"") < store_source.index("dataset.windowMode = \"store\"")

css = (ROOT / "ui" / "toast.css").read_text(encoding="utf-8")
for mode in ("store", "refusal", "prose", "archive", "evidence"):
    assert f"body[data-window-mode=\"{mode}\"] .settings" not in css, mode
assert ":not(#app-body):not(#settings-panel)" in css
assert "body:not([data-window-mode=\"store\"]) #store-panel" in css
assert "#app-body[hidden]" in css
assert "app-body-injected" in (ROOT / "app_package.py").read_text(encoding="utf-8")
assert "app-sibling-panel" in (ROOT / "app_package.py").read_text(encoding="utf-8")
assert "if (document.body.dataset.windowMode === \"settings\")" in script
assert "const panel = $(\"#settings-panel\");" in script
print("app store window ok: floating launch, isolated body, settings reachable")

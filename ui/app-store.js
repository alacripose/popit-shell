// The App store's own script. It is part of the store package, so it rides that package's
// signature and no other app's.
//
// The catalogue is not this page's: it is read from the Debian machine over the shell's carrier
// (`/api/toast/store/catalogue`). The views are the iOS 6 App Store's: a featured list, one app's
// page, an install or subscribe action, an updates list and a search. The chrome, the controls and
// the palette are the settings baseline's, taken through `data-contour` and the shared classes.
const state = { catalogue: null, view: "featured", selected: "", query: "" };

const $ = (selector) => document.querySelector(selector);
const text = (selector, value) => {
  const node = $(selector);
  if (node) node.textContent = value;
};

async function read() {
  text("#store-state", "reading the Debian store");
  text("#store-source", "source —");
  const reply = await fetch("/api/toast/store/catalogue", { cache: "no-store" })
    .then((response) => response.json())
    .catch((error) => ({ ok: false, refused: "store-read-failed", detail: String(error) }));
  state.catalogue = reply;
  const rows = (reply && reply.apps) || [];
  const source = reply && reply.ok
    ? `source ${reply.source} · ${reply.host} · ${reply.at} · ${rows.length} apps`
    : `source refused · ${reply.refused || "unknown"}${reply.detail ? " · " + reply.detail : ""}`;
  text("#store-source", source);
  text("#store-state", reply && reply.ok ? `${rows.filter((row) => row.verified).length}/${rows.length} verified` : "refused");
  text("#store-note", reply && reply.ok ? `debian store · ${reply.host} · ${reply.store || "app-store.json"}` : "debian store unreachable");
  render();
}

function row(app, onOpen) {
  const line = document.createElement("div");
  line.className = "session-row";
  line.dataset.refused = String(!app.verified);
  line.setAttribute("role", "listitem");
  const name = document.createElement("span");
  name.className = "session-name";
  name.textContent = `${app.subscribed ? "● " : ""}${app.name}`;
  const kind = document.createElement("span");
  kind.textContent = String(app.kind || "");
  const identity = document.createElement("span");
  identity.className = "session-root";
  identity.textContent = String(app.identity || (app.refused && app.refused.code) || "unverified");
  // The state column says what this desk holds for the app, and which revision the store publishes:
  // "not installed · rev 110", "installed rev 110", "installed rev 1 · rev 110 available".
  const status = document.createElement("span");
  const held = Number(app.installed_revision || 0);
  const published = Number(app.revision || 0);
  status.className = "session-root";
  status.textContent = held
    ? `installed rev ${held}${published > held ? ` · rev ${published} available` : ""}`
    : `not installed · rev ${published}`;
  const act = document.createElement("button");
  act.type = "button";
  act.dataset.contour = "card";
  // One button per row, and it is the act the row's own state asks for: take it, or take it off.
  act.textContent = held ? "Remove" : "Install";
  act.disabled = !app.verified;
  act.addEventListener("click", (event) => {
    event.stopPropagation();
    actOn(app.name, held ? "remove" : "install");
  });
  line.append(name, kind, identity, status, act);
  line.addEventListener("click", () => onOpen(app.name));
  return line;
}

function updateRow(app) {
  const line = document.createElement("div");
  line.className = "session-row";
  line.setAttribute("role", "listitem");
  const name = document.createElement("span");
  name.className = "session-name";
  name.textContent = String(app.name);
  const change = document.createElement("span");
  change.className = "session-root";
  change.textContent = `rev ${app.installed_revision} → rev ${app.revision}`;
  const audit = document.createElement("span");
  audit.textContent = String(app.ui_audit || "pending");
  const act = document.createElement("button");
  act.type = "button";
  act.dataset.contour = "card";
  act.textContent = "Update";
  act.addEventListener("click", (event) => {
    event.stopPropagation();
    actOn(app.name, "install");
  });
  line.append(name, change, audit, act);
  line.addEventListener("click", () => open(app.name));
  return line;
}

function render() {
  const reply = state.catalogue || {};
  const apps = (reply.apps || []).slice();
  const featured = $("#store-table");
  if (featured) {
    featured.replaceChildren();
    if (!apps.length) {
      const empty = document.createElement("div");
      empty.className = "session-row";
      empty.textContent = reply.ok ? "the Debian store lists no apps" : `refused · ${reply.refused || "unknown"}`;
      featured.append(empty);
    }
    for (const app of apps) featured.append(row(app, open));
  }
  const updated = apps.filter((app) => app.verified && app.update);
  const updates = $("#store-updates-list");
  if (updates) {
    updates.replaceChildren();
    // Updates names the change, not only the app: what this desk holds and what the store now
    // publishes, as two revisions.
    for (const app of updated) updates.append(updateRow(app));
    if (!updated.length) {
      const none = document.createElement("div");
      none.className = "session-row";
      none.textContent = "all installed apps are current";
      updates.append(none);
    }
  }
  text("#store-updates-note", `${updated.length} update${updated.length === 1 ? "" : "s"} available`);
  const latest = apps.reduce((most, app) => Math.max(most, Number(app.revision || 0)), 0);
  text("#store-updates-latest", `latest revision ${latest}`);
  const found = apps.filter((app) => !state.query || app.name.toLowerCase().includes(state.query));
  const results = $("#store-search-list");
  if (results) {
    results.replaceChildren();
    for (const app of found) results.append(row(app, open));
  }
  text("#store-search-count", String(found.length));
  show(state.view);
}

function show(view) {
  state.view = view;
  for (const pane of document.querySelectorAll("[data-store-pane]")) {
    pane.hidden = pane.dataset.storePane !== view;
  }
  for (const tab of document.querySelectorAll("[data-store-view]")) {
    tab.setAttribute("aria-selected", String(tab.dataset.storeView === view));
  }
}

function open(name) {
  const app = ((state.catalogue || {}).apps || []).find((row) => row.name === name);
  if (!app) return;
  state.selected = name;
  text("#store-page-name", app.name);
  text("#store-page-price", app.subscribed ? "installed" : "free");
  text("#store-page-identity", String(app.identity || app.refused?.code || "unverified"));
  text("#store-page-summary", String(app.summary || app.kind || ""));
  text("#store-page-state", `audit ${app.ui_audit || "pending"} · ${app.update ? "update available" : "current"} · driver ${app.driver || "none"}`);
  const held = Number(app.installed_revision || 0);
  const published = Number(app.revision || 0);
  text("#store-page-revision",
       held ? `revision ${held} installed · ${published} published` : `revision ${published} published · not installed`);
  text("#store-page-audit", `audit ${app.ui_audit || "pending"}${app.subscribed ? " · subscribed" : ""}`);
  const install = $("#store-page-install");
  if (install) {
    install.textContent = held && published > held ? `Update to ${published}` : "Install";
    install.disabled = !app.verified;
    install.onclick = () => actOn(app.name, "install");
  }
  const subscribe = $("#store-page-subscribe");
  if (subscribe) {
    subscribe.disabled = !app.verified || app.subscribed;
    subscribe.textContent = app.subscribed ? "Subscribed" : "Subscribe";
    subscribe.onclick = () => actOn(app.name, "subscribe");
  }
  const remove = $("#store-page-remove");
  if (remove) {
    remove.disabled = !held;
    remove.onclick = () => actOn(app.name, "remove");
  }
  show("detail");
}

async function actOn(name, act) {
  text("#store-note", `${act} ${name} · asking the Debian store`);
  const reply = await fetch("/api/toast/store/act", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ app: name, act }),
  }).then((response) => response.json()).catch((error) => ({ ok: false, refused: "store-act-failed", detail: String(error) }));
  text("#store-note", reply.ok ? `${act} ${name} · recorded on ${reply.host}` : `${act} ${name} refused · ${reply.refused}${reply.detail ? " · " + reply.detail : ""}`);
  if (reply.ok) await read();
}

function wire() {
  for (const tab of document.querySelectorAll("[data-store-view]")) {
    tab.addEventListener("click", () => show(tab.dataset.storeView));
  }
  $("#store-back")?.addEventListener("click", () => show("featured"));
  $("#store-refresh")?.addEventListener("click", () => read());
  $("#store-query")?.addEventListener("input", (event) => { state.query = String(event.target.value || "").toLowerCase(); render(); });
  read();
}

// The panel is mounted by the desk's store controller, so the view waits for it instead of
// assuming the page order.
function ready() {
  if ($("#store-panel") && !$("#store-panel").dataset.wired) {
    $("#store-panel").dataset.wired = "1";
    wire();
    return;
  }
  const root = $("#app-body") || document.body;
  new MutationObserver(ready).observe(root, { childList: true, subtree: true });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", ready);
} else {
  ready();
}

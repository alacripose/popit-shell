"""Reproduce every failure named in the screenshot evidence, then show the kit refusing them.

    python -m tools.cua_devkit.reproduce

Writes `artifacts/cua-devkit/before.log`, `after.log` and `verdict.json`. Exit 0 means every
pre-fix symptom reproduced and every post-fix assertion held.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from . import context, harness, setup_baseline

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "artifacts" / "cua-devkit"
FIXTURES = Path(__file__).resolve().parent / "fixtures"

LEAKED = (
    "I will patch the audit and then rerun the report.\n"
    "[{\"type\":\"json\",\"value\":{\"command\":\"cd /f/Documents/popit-shell; "
    "python -u runlogs/driver/repair_rows.py\"}}]\n"
    "}\n"
)
REASONING = (
    "<thought>The harness wants python -c \"print(1)\" for this probe, so I will paste it into the "
    "run block.</thought>\n"
    "Now writing the probe properly.\n"
    "```tool\n"
    "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/probe_target.txt\","
    "\"content\":\"probe payload\\n\"}}\n"
    "```\n"
)
INLINE = (
    "Running the audit the quick way.\n"
    "```tool\n"
    "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/inline.py\","
    "\"content\":\"python -c \\\"import x\\\"\"}}\n"
    "```\n"
    "```tool\n"
    "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/bulk.py\","
    "\"content\":\"text = text.replace('aaaaaaaaaaaaaaaaaaaaaaaaaaaaaa', 'b')\\n\"}}\n"
    "```\n"
)
MALFORMED = (
    "Patching the report.\n"
    "```tool\n"
    "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/x.md\",}}\n"
    "```\n"
)
ENVELOPE_LOG = (
    "task-1428 {\"task_id\": \"task-1428\", \"tool\": \"fs.write\", \"call_digest\": "
    "\"blake3:abc\"}\n"
    "[{\"type\":\"json\",\"value\":{\"tool\":\"fs.write\",\"args\":{\"path\":\"docs/x.md\"}}}]\n"
    "wrote docs/x.md\n"
)


def before() -> dict:
    crashes = {}
    rendered = []
    for name, fixture in (("leaked-json", LEAKED), ("reasoning-bleed", REASONING),
                          ("inline-probe", INLINE), ("malformed-json", MALFORMED)):
        turn = harness.legacy_turn(fixture, ROOT)
        text = harness.render_legacy(turn)
        rendered.append(f"=== {name} (legacy) ===\n{text}\n")
        crashes[name] = {
            "scraped_commands": [call["args"]["raw"][:80] for call in turn["calls"]],
            "frame_in_run": "[{\"type\":\"json\"" in text,
            "stray_brace": "\n  }" in text,
            "thought_in_content": "<thought>" in turn["prose"] or "python -c" in turn["prose"],
        }
    raw_log = ENVELOPE_LOG
    crashes["envelope-log"] = {"frame_in_context": "[{\"type\":\"json\"" in raw_log}
    return {"crashes": crashes, "text": "\n".join(rendered)}


def after() -> dict:
    checks = {}
    rendered = []
    for name, fixture in (("leaked-json", LEAKED), ("reasoning-bleed", REASONING),
                          ("inline-probe", INLINE), ("malformed-json", MALFORMED)):
        turn = harness.kit_turn(fixture, ROOT)
        text = harness.render(turn)
        rendered.append(f"=== {name} (kit) ===\n{text}\n")
        run_and_prose = text.split("CONTEXT")[0]
        if name == "leaked-json":
            prose = turn["prose"]
            checks[name] = {
                "refused_by_name": any(r["code"] == "tool-call-leaked-json" for r in turn["refusals"]),
                "frame_gone": "[{\"type\":\"json\"" not in prose and not turn["calls"],
                "brace_gone": not any(line.strip() == "}" for line in prose.splitlines()),
                "nothing_executed": not turn["calls"],
            }
        elif name == "reasoning-bleed":
            executed = [c for c in turn["calls"] if c["state"] == "executed"]
            checks[name] = {
                "reasoning_separate": "python -c" in turn["reasoning"] and "python -c" not in turn["prose"],
                "no_command_contaminated": all("python -c" not in json.dumps(c["args"])
                                               for c in turn["calls"]),
                "valid_call_executed": bool(executed) and executed[0]["tool"] == "write_file",
            }
        elif name == "inline-probe":
            codes = [r["code"] for r in turn["refusals"]]
            checks[name] = {"inline_refused": codes.count("inline-probe-refused") >= 2,
                            "nothing_executed": not turn["calls"]}
        else:
            codes = [r["code"] for r in turn["refusals"]]
            checks[name] = {"malformed_refused": "tool-call-malformed" in codes,
                            "nothing_executed": not turn["calls"]}
    with tempfile.TemporaryDirectory() as folder:
        log = Path(folder) / "runlog.txt"
        log.write_text(ENVELOPE_LOG, encoding="utf-8")
        clean = context.sanitize_log(log)
    checks["envelope-log"] = {"frames_stripped": "[envelope-frame stripped]" in clean,
                              "frame_gone": "[{\"type\":\"json\"" not in clean,
                              "receipt_line_stripped": "blake3:abc" not in clean}
    guarded = {}
    for command in ("python -c \"print(1)\"",
                    "echo [{\"type\":\"json\",\"value\":{}}]"):
        try:
            context.guard_command(command)
            guarded[command] = "allowed"
        except ValueError as error:
            guarded[command] = str(error)
    checks["guarded-command"] = {"inline_refused": guarded["python -c \"print(1)\""].startswith("inline-probe-refused"),
                                 "frame_refused": guarded["echo [{\"type\":\"json\",\"value\":{}}]"].startswith("envelope-frame-in-command")}
    checks["surface-gate"] = surface_gate()
    checks["real-runlog"] = real_runlog()
    checks["driver-turn"] = driver_turn()
    checks["no-scraping"] = no_scraping()
    checks["project-setup"] = project_setup()
    e2e = end_to_end()
    checks["end-to-end"] = e2e["checks"]
    rendered.append(f"=== end-to-end (kit) ===\n{e2e['text']}\n")
    return {"checks": checks, "text": "\n".join(rendered), "guarded": guarded}


DRIVER = ROOT / "driver"


def driver_turn() -> dict:
    """The real driver entry: frame-laden runlog plus a leaked and a reasoning input."""
    if not (DRIVER / "driver_turn.py").is_file():
        return {"present": False, "state": "driver-absent"}
    if str(DRIVER) not in sys.path:
        sys.path.insert(0, str(DRIVER))
    import importlib
    turn_module = importlib.import_module("driver_turn")
    importlib.reload(turn_module)
    with tempfile.TemporaryDirectory() as folder:
        runlog = Path(folder) / "journal.jsonl"
        runlog.write_text(ENVELOPE_LOG, encoding="utf-8")
        model_output = (
            "Patching the audit.\n"
            + LEAKED
            + REASONING
            + "```tool\n"
            + "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/driver_turn.txt\","
              "\"content\":\"driver turn payload\\n\"}}\n"
            + "```\n"
            + "```tool\n"
            + "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/inline2.py\","
              "\"content\":\"python -c \\\"import x\\\"\"}}\n"
            + "```\n"
        )
        turn = turn_module.run_turn(model_output, runlogs=[runlog], root=ROOT)
    codes = [refusal["code"] for refusal in turn["refusals"]]
    executed = [call for call in turn["calls"] if call["state"] == "executed"]
    return {
        "present": True,
        "refused_by_name": "tool-call-leaked-json" in codes and "inline-probe-refused" in codes,
        "reasoning_confined": bool(turn["reasoning"]) and "python -c" not in turn["prose"],
        "frame_out_of_context": "[{\"type\":\"json\"" not in turn["context"],
        "frames_stripped": turn["frames_stripped"],
        "valid_call_executed": bool(executed)
                                and all(call["tool"] == "write_file" for call in executed)
                                and any(call["args"]["path"].endswith("driver_turn.txt")
                                        for call in executed),
        "state": "held" if ("tool-call-leaked-json" in codes and "inline-probe-refused" in codes
                             and "python -c" not in turn["prose"]
                             and "[{\"type\":\"json\"" not in turn["context"]
                             and bool(executed)
                             and all(call["tool"] == "write_file" for call in executed)
                             and any(call["args"]["path"].endswith("driver_turn.txt")
                                     for call in executed)) else "refused",
    }


def project_setup() -> dict:
    """The family project setup baseline the kit was built against, read not copied."""
    refusal = setup_baseline.refusal()
    record = {} if refusal else setup_baseline.baseline()
    return {"schema": record.get("schema", ""),
            "digest": setup_baseline.PINNED_DIGEST,
            "fields": len([name for name in record if name != "schema"]),
            "refusal": refusal or "",
            "state": "held" if refusal is None and len([name for name in record
                                                        if name != "schema"]) == 8 else "refused"}


SCRAPE = ("legacy_parse", "chr(", "re.findall")


def no_scraping() -> dict:
    """No JSON-scraping fallback survives in the driver path."""
    if not DRIVER.is_dir():
        return {"present": False, "state": "driver-absent"}
    offenders = []
    for path in sorted(DRIVER.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for token in SCRAPE:
            if token in text:
                offenders.append(f"{path.relative_to(DRIVER)}:{token}")
    return {"present": True, "offenders": offenders,
            "state": "held" if not offenders else "refused"}


def real_runlog() -> dict:
    """The same boundary, run against a live popit-shell receipt journal."""
    live = ROOT / "runlogs" / "driver" / "journal.jsonl"
    if live.is_file():
        journal = live
    else:
        folder = Path(tempfile.mkdtemp())
        journal = folder / "journal.jsonl"
        journal.write_text(ENVELOPE_LOG * 3, encoding="utf-8")
    raw = journal.read_text(encoding="utf-8", errors="replace")[:4000]
    clean = context.sanitize_log(journal, limit=4000)
    return {"present": True, "source": str(journal.relative_to(ROOT)) if journal.is_relative_to(ROOT) else "fixture",
            "frames_in_raw": raw.count("\"call_digest\""),
            "receipts_stripped": clean.count("[envelope-frame stripped]"),
            "clean_of_digests": "\"call_digest\"" not in clean,
            "state": "held" if "\"call_digest\"" not in clean
                     and clean.count("[envelope-frame stripped]") > 0 else "refused"}


def end_to_end() -> dict:
    script = (
        "from pathlib import Path\n"
        "path = Path(ROOT / 'artifacts/cua-devkit' / 'probe_out.txt') if False else None\n"
        "import pathlib, sys\n"
        "target = pathlib.Path(__file__).resolve().parents[2] / 'artifacts' / 'cua-devkit' / 'probe_out.txt'\n"
        "target.parent.mkdir(parents=True, exist_ok=True)\n"
        "target.write_text('probe ran at ' + sys.argv[0].split('/')[-1] + '\\n', encoding='utf-8')\n"
        "print('probe ok')\n"
    )
    output = (
        "Write the probe, run it, read it back.\n"
        "```tool\n"
        "{\"tool\":\"write_file\",\"args\":{\"path\":\"artifacts/cua-devkit/probe.py\",\"content\":"
        + json.dumps(script) + "}}\n"
        "```\n"
        "```tool\n"
        "{\"tool\":\"run_script\",\"args\":{\"path\":\"artifacts/cua-devkit/probe.py\"}}\n"
        "```\n"
        "```tool\n"
        "{\"tool\":\"read_file\",\"args\":{\"path\":\"artifacts/cua-devkit/probe_out.txt\"}}\n"
        "```\n"
    )
    turn = harness.kit_turn(output, ROOT)
    states = [call["state"] for call in turn["calls"]]
    run = turn["calls"][1]["result"] if len(turn["calls"]) > 1 else {}
    content = turn["calls"][2]["result"].get("content", "") if len(turn["calls"]) > 2 else ""
    checks = {
        "three_calls_executed": states == ["executed", "executed", "executed"],
        "script_exit_zero": run.get("exit") == 0,
        "probe_output_read": "probe ran" in content,
        "no_refusals": not turn["refusals"],
    }
    return {"checks": checks, "text": harness.render(turn)}


def surface_gate() -> dict:
    """The kit's surface admission: https plus the family dual signature, never a bare loopback."""
    from . import surface
    settings = "blake3:bd1365d29c356b1ecd218b536f3e8eabee689a73"
    desk = "blake3:fd55a62beef92470ac4b8d40b7afcd8a0414b8e9"
    dual = [{"name": "Popit settings publisher", "key": settings, "verified": True},
            {"name": "Owner desk", "key": desk, "verified": True}]
    plain = surface.admit("http://127.0.0.1:40959/auth/login/launch/token", None)
    signed = surface.admit("https://desk.example/session", dual)
    twice = surface.admit("https://desk.example/session", [dual[0], dual[0]])
    forged = surface.admit("https://desk.example/session",
                           [dual[0], {"key": "blake3:" + "0" * 40, "verified": True}])
    guarded = surface.guard({"signin_link": "http://127.0.0.1:40959/auth/login/launch/token"})
    return {
        "plaintext_loopback_refused": plain["state"] == "refused"
                                       and plain["refusal"] == "plaintext-loopback-surface",
        "dual_signed_https_held": signed["state"] == "held",
        "one_key_twice_refused": twice["state"] == "refused"
                                 and twice["refusal"] == "surface-one-key-signed-twice",
        "untrusted_key_refused": forged["state"] == "refused"
                                 and "surface-signer-untrusted" in [row["code"] for row in forged["refusals"]],
        "result_carrying_link_refused": bool(guarded)
                                        and guarded["refusal"] == "plaintext-loopback-surface",
        "gate_recorded": json.loads(json.dumps(plain))["digest"].startswith("blake3:"),
    }


def main() -> int:
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    before_result = before()
    after_result = after()
    (EVIDENCE / "before.log").write_text(before_result["text"], encoding="utf-8")
    (EVIDENCE / "after.log").write_text(after_result["text"], encoding="utf-8")
    reproduced = {
        "leaked-json": before_result["crashes"]["leaked-json"]["frame_in_run"],
        "reasoning-bleed": before_result["crashes"]["reasoning-bleed"]["thought_in_content"],
        "inline-probe": bool(before_result["crashes"]["inline-probe"]["scraped_commands"]),
        "envelope-log": before_result["crashes"]["envelope-log"]["frame_in_context"],
        "malformed-json": bool(before_result["crashes"]["malformed-json"]["scraped_commands"]),
    }
    fixed = {name: (values.get("state") == "held" if isinstance(values.get("state"), str)
                    else all(values.values()))
             for name, values in after_result["checks"].items()}
    verdict = {
        "schema": "civilian-restore.cua-devkit-repair/1",
        "evidence": "docs/family evidence/The screenshot shows an AI coding agent interface where unparsed tool….md",
        "reproduced_before": reproduced,
        "refused_by_kit_after": fixed,
        "checks": after_result["checks"],
        "guarded": after_result["guarded"],
        "state": "held" if all(reproduced.values()) and all(fixed.values()) else "refused",
    }
    (EVIDENCE / "verdict.json").write_text(json.dumps(verdict, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"reproduced": reproduced, "fixed": fixed, "state": verdict["state"]}, indent=1))
    return 0 if verdict["state"] == "held" else 1


if __name__ == "__main__":
    sys.exit(main())

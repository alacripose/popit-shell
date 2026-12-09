"""The evidence for the three programs: every named refusal is exercised here.

Run: python tools/test_family_security.py
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

TEMP = pathlib.Path(tempfile.mkdtemp(prefix="family-security-"))
os.environ["POPIT_CUA_STATE"] = str(TEMP / "cua")
os.environ["POPIT_PRESENCE_STATE"] = str(TEMP / "presence")
os.environ["POPIT_KIT_ROOTS"] = str(ROOT) + os.pathsep + str(ROOT.parent)

import cua_gateway as gateway  # noqa: E402
import devkit_ratchet as ratchet  # noqa: E402
import envelope  # noqa: E402
import presence_vector as presence  # noqa: E402

KEYS = {}
for name in ("desk", "owner", "rogue"):
    private = TEMP / "keys" / (name + ".key")
    public = TEMP / "keys" / (name + ".pem")
    envelope.keygen(private, public)
    KEYS[name] = (str(private), str(public))


def act(**overrides) -> dict:
    base = {"caller": "buffy", "transport": "tls", "tool": "fs.write", "ticket": "197",
            "paths": [str(ROOT / "tools" / "devkit_ratchet.py")]}
    base.update(overrides)
    return base


def refusal(call, *args, **kwargs) -> str:
    try:
        call(*args, **kwargs)
    except (ratchet.Refused, gateway.Refused) as error:
        return error.code
    return "admitted"


class RatchetTests(unittest.TestCase):
    def test_window_agrees_with_refused_app(self):
        self.assertEqual(ratchet.misalignment_tolerance(), ratchet.TOLERANCE_SECONDS)

    def test_admitted_act(self):
        report = ratchet.preflight(act())
        self.assertTrue(report["admitted"])
        self.assertEqual(report["ticket"], "197")

    def test_transport_must_be_tls(self):
        self.assertEqual(refusal(ratchet.preflight, act(transport="http")), "transport-not-tls")

    def test_caller_absent(self):
        self.assertEqual(refusal(ratchet.preflight, act(caller="")), "caller-absent")

    def test_ticket_absent(self):
        self.assertEqual(refusal(ratchet.preflight, act(ticket="")), "ticket-absent")

    def test_drive_the_kit_does_not_bind(self):
        code = refusal(ratchet.preflight, act(paths=["D:/home/<user>/notes.md"]))
        self.assertEqual(code, "root-unbound")

    def test_path_escape(self):
        code = refusal(ratchet.preflight, act(paths=[str(ROOT / ".." / "x.py")]))
        self.assertEqual(code, "path-escape")

    def test_ui_work_is_not_authorized(self):
        code = refusal(ratchet.preflight, act(paths=[str(ROOT / "ui" / "toast.html")]))
        self.assertEqual(code, "ui-work-not-authorized")

    def test_refused_app_stays_refused(self):
        code = refusal(ratchet.preflight, act(paths=[str(ROOT / "tools" / "misalignment.py")]))
        self.assertEqual(code, "refused-app-touched")

    def test_gate_change_refused(self):
        code = refusal(ratchet.preflight, act(paths=[str(ROOT / "docs" / "app-store.json")]))
        self.assertEqual(code, "gate-change-refused")

    def test_code_needs_the_debian_cua_machine(self):
        code = refusal(ratchet.preflight, act(codegen=True, code_source="openai"))
        self.assertEqual(code, "code-source-not-debian-cua")
        report = ratchet.preflight(act(codegen=True, code_source="debian-cua-dialin"))
        self.assertTrue(report["admitted"])

    def test_postcheck_inside_and_outside_the_window(self):
        path = str(ROOT / "tools" / "devkit_ratchet.py")
        rows = [{"tool": "fs.write", "status": "ok", "at": "2026-12-01T10:00:00Z",
                 "paths": [path]}]
        inside = ratchet.postcheck({"paths": [path]}, rows=rows,
                                   mtimes={path.lower(): "2026-12-01T10:00:03Z"})
        self.assertEqual(inside["state"], "inside-window")
        outside = ratchet.postcheck({"paths": [path]}, rows=rows,
                                    mtimes={path.lower(): "2026-12-01T10:00:40Z"})
        self.assertEqual(outside["code"], "outside-misalignment-window")


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for name in ("desk", "owner"):
            gateway.trust_key(pathlib.Path(KEYS[name][1]).read_text(encoding="utf-8"), name)
        cls.pair = gateway.start(0)
        cls.port = cls.pair["port"]
        cls.cert = cls.pair["cert"]

    @classmethod
    def tearDownClass(cls):
        gateway.stop(cls.pair)

    def dual(self):
        return [KEYS["desk"], KEYS["owner"]]

    def post(self, packet):
        import http.client
        import ssl
        context = ssl.create_default_context(cafile=self.cert)
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=context,
                                                 timeout=20)
        try:
            connection.request("POST", "/act", body=json.dumps(packet).encode("utf-8"),
                               headers={"Content-Type": "application/json"})
            return json.loads(connection.getresponse().read().decode("utf-8"))
        finally:
            connection.close()

    def test_dual_signature_admitted(self):
        result = gateway.probe(self.port, self.dual(), cert=self.cert)
        self.assertTrue(result["admitted"])
        self.assertIn("blake3:", result["receipt"]["content_digest"])

    def test_single_signature_refused(self):
        result = gateway.send(self.port, gateway.act_body("probe"), [KEYS["desk"]],
                              cert=self.cert)
        self.assertEqual(result["refused"]["code"], "signature-absent")

    def test_same_key_twice_refused(self):
        result = gateway.send(self.port, gateway.act_body("probe"),
                              [KEYS["desk"], KEYS["desk"]], cert=self.cert)
        self.assertEqual(result["refused"]["code"], "signature-not-dual")

    def test_untrusted_signer_refused(self):
        result = gateway.send(self.port, gateway.act_body("probe"),
                              [KEYS["desk"], KEYS["rogue"]], cert=self.cert)
        self.assertEqual(result["refused"]["code"], "signature-untrusted")

    def test_digest_mismatch_refused(self):
        packet = gateway.packet(gateway.act_body("probe"), self.dual())
        packet["body"]["caller"] = "intruder"
        self.assertEqual(self.post(packet)["refused"]["code"], "digest-mismatch")

    def test_tampered_signature_refused(self):
        packet = gateway.packet(gateway.act_body("probe"), self.dual())
        packet["signatures"][0]["signature"] = "A" * 88
        self.assertEqual(self.post(packet)["refused"]["code"], "signature-invalid")

    def test_replay_refused(self):
        packet = gateway.packet(gateway.act_body("probe"), self.dual())
        self.assertTrue(self.post(packet)["admitted"])
        self.assertEqual(self.post(packet)["refused"]["code"], "act-replay")

    def test_stale_act_refused(self):
        old = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=20)
        body = gateway.act_body("probe")
        body["at"] = old.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        packet = gateway.packet(body, self.dual())
        self.assertEqual(self.post(packet)["refused"]["code"], "act-stale")

    def test_plaintext_refused_at_the_tls_listener(self):
        result = gateway.plain_attempt(self.port)
        self.assertEqual(result["refused"]["code"], "transport-unverified")
        time.sleep(0.4)
        rows = [json.loads(line) for line in
                gateway.paths()["receipts"].read_text(encoding="utf-8").splitlines()
                if line.strip()]
        self.assertTrue(any(row.get("event") == "transport-unverified" for row in rows))

    def test_presence_visible_only_while_probed(self):
        presence.probe_once(self.port, self.dual(), cert=self.cert)
        report = presence.show()
        self.assertTrue(report["visible"])
        self.assertEqual(len(report["state"]["vector"]), presence.DIMENSIONS)


class PresenceTests(unittest.TestCase):
    def setUp(self):
        presence.withdraw("test-setup")

    def test_stale_probe_is_not_visible(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        presence.record({"admitted": True, "receipt": {"content_digest": "blake3:aa"}},
                        at=now - datetime.timedelta(minutes=5))
        report = presence.show(now)
        self.assertFalse(report["visible"])
        self.assertEqual(report["reason"], "probe-stale")

    def test_withdrawal_hides_presence(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        presence.record({"admitted": True, "receipt": {"content_digest": "blake3:bb"}}, at=now)
        self.assertTrue(presence.show(now)["visible"])
        presence.withdraw("operator")
        self.assertFalse(presence.show(now)["visible"])

    def test_tampered_vector_is_not_visible(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        presence.record({"admitted": True, "receipt": {"content_digest": "blake3:cc"}}, at=now)
        state = presence.read()
        state["vector"] = [0.0] * presence.DIMENSIONS
        presence.write(state)
        report = presence.show(now)
        self.assertFalse(report["visible"])
        self.assertEqual(report["reason"], "vector-mismatch")

    def test_refused_probe_withdraws_by_name(self):
        presence.record({"admitted": False, "refused": {"code": "signature-absent"}})
        report = presence.show()
        self.assertFalse(report["visible"])
        self.assertEqual(report["reason"], "signature-absent")


if __name__ == "__main__":
    unittest.main(verbosity=2)

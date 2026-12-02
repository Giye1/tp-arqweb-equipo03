import hashlib
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from verificar import main


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.reports = {
            "unit": ET.Element("testsuite"),
            "gateway": ET.Element("testsuite"),
            "deliveries": ET.Element("testsuite"),
        }
        self.add_cases("unit", "test_notify.SubscriptionTests", (
            "test_create_encrypt_list_and_delete",
        ))
        self.add_cases("gateway", "test_gateway.GatewayTests", (
            "test_subscription_lifecycle",
            "test_invalid_entries_and_private_backend_routes",
        ))
        self.add_cases("deliveries", "test_deliveries.Deliveries", (
            "test_t1_exact_signed_bytes_and_altered_signature",
            "test_t2_backoff_then_success",
            "test_t3_permanent_failure_and_slow_receiver_isolation",
            "test_t4_restart_pending_and_duplicate_event",
            "test_429_and_exhausted_dlq",
            "test_transient_disconnect_retries",
            "test_expired_reservation_recovers_after_restart",
            "test_r5_observability",
        ))

    def add_cases(self, suite, classname, names):
        for name in names:
            ET.SubElement(self.reports[suite], "testcase", classname=classname, name=name)

    def write_reports(self):
        for name, root in self.reports.items():
            for attribute, xpath in (
                ("tests", "testcase"), ("failures", "testcase/failure"),
                ("errors", "testcase/error"), ("skipped", "testcase/skipped"),
            ):
                root.set(attribute, str(len(root.findall(xpath))))
            ET.ElementTree(root).write(self.directory / f"{name}.xml")

    def verify(self, expected_exit):
        self.assertEqual(main(self.directory), expected_exit)
        self.output = json.loads((self.directory / "verificacion.json").read_text())
        requirements = self.output["requisitos"]
        self.assertEqual([entry["id"] for entry in requirements], [f"R{i}" for i in range(1, 6)])
        for entry in requirements:
            self.assertEqual(set(entry), {"id", "resultado", "detalle"})
            self.assertTrue(entry["detalle"])
        return {entry["id"]: entry["resultado"] for entry in requirements}

    def test_complete_passing_reports(self):
        self.write_reports()
        self.assertEqual(set(self.verify(0).values()), {"pasa"})
        self.assertEqual(self.output["resultado"], "aprobado")
        for name, report in self.output["informes"].items():
            self.assertEqual(report["sha256"], hashlib.sha256(
                (self.directory / f"{name}.xml").read_bytes()
            ).hexdigest())
        for number in range(1, 5):
            self.assertEqual(self.output["verificaciones"][f"T{number}"]["estado"], "aprobado")

    def test_missing_report(self):
        del self.reports["gateway"]
        self.write_reports()
        self.assertEqual(self.verify(1)["R1"], "falla")
        self.assertEqual(self.output["verificaciones"]["R1"]["estado"], "no_ejecutado")

    def test_missing_case(self):
        self.reports["deliveries"].remove(self.reports["deliveries"][0])
        self.write_reports()
        self.assertEqual(self.verify(1)["R2"], "falla")
        self.assertEqual(self.output["verificaciones"]["T1"]["estado"], "no_ejecutado")

    def test_failed_errored_or_skipped_case(self):
        case = self.reports["deliveries"][3]
        for tag, state in (("failure", "fallido"), ("error", "fallido"), ("skipped", "omitido")):
            with self.subTest(tag=tag):
                marker = ET.SubElement(case, tag)
                self.write_reports()
                requirements = self.verify(1)
                self.assertEqual(requirements["R2"], "falla")
                self.assertEqual(requirements["R4"], "falla")
                self.assertEqual(self.output["verificaciones"]["T4"]["estado"], state)
                case.remove(marker)

    def test_inconsistent_summary(self):
        self.write_reports()
        self.reports["deliveries"].set("skipped", "1")
        ET.ElementTree(self.reports["deliveries"]).write(self.directory / "deliveries.xml")
        self.assertEqual(self.verify(1)["R5"], "falla")
        self.assertEqual(self.output["informes"]["deliveries"]["estado"], "invalido")

    def test_malformed_report(self):
        self.write_reports()
        (self.directory / "deliveries.xml").write_text("<testsuite>")
        self.assertEqual(self.verify(1)["R5"], "falla")
        self.assertEqual(self.output["informes"]["deliveries"]["estado"], "invalido")


if __name__ == "__main__":
    unittest.main()

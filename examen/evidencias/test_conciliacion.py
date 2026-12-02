"""Regresiones offline del colector Docker y de la conciliación E1-02."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from conciliar_intentos import parse_attempts, reconcile
from operacion_docker import attempt_logs

EVIDENCE = Path(__file__).parent / "EX-B-E1-02"


class EvidenceTest(unittest.TestCase):
    def test_docker_service_logs_keeps_stderr_and_filters_unrelated_lines(self):
        row = json.loads((EVIDENCE / "intentos.jsonl").read_bytes().splitlines()[0])
        run = subprocess.run

        def docker_stub(command, **kwargs):
            self.assertEqual(command[:6], ["sudo", "-n", "docker", "service", "logs", "--raw"])
            other = dict(row, subscription_id="otra")
            code = "import sys; print(sys.argv[1]); print('aviso', file=sys.stderr); print(sys.argv[2], file=sys.stderr)"
            return run([sys.executable, "-c", code, json.dumps(other), json.dumps(row)], **kwargs)

        with patch("operacion_docker.subprocess.run", side_effect=docker_stub):
            logs = attempt_logs(row["subscription_id"], {row["event_id"]}, row["timestamp"])
        expected = parse_attempts(json.dumps(row), row["subscription_id"], {row["event_id"]})
        self.assertEqual(len(expected[row["event_id"]]), 1)
        self.assertEqual(logs, expected)

    def test_reconciles_all_recovered_attempts(self):
        result = reconcile(EVIDENCE)
        self.assertEqual(result["resultado_original"], "incompleto")
        self.assertEqual(result["intentos_por_resultado"], {"delivered": 15, "connection_error": 15})
        self.assertEqual(result["intentos_totales"], 30)
        self.assertEqual(result["recuperadas"], 5)
        self.assertEqual(result["latencia_normal_ms"],
                         {"promedio": 602.371, "minima": 431.885, "maxima": 806.414})

    def test_refuses_missing_attempt_logs(self):
        with patch("conciliar_intentos.parse_attempts",
                   side_effect=lambda _raw, _subscription, ids: dict.fromkeys(ids, [])):
            with self.assertRaisesRegex(ValueError, "Intentos ausentes"):
                reconcile(EVIDENCE)

"""Validacion local del observador; no ejecuta tc ni accede a ninguna VM."""
import ast
import importlib.util
from pathlib import Path
import unittest

PATH = Path(__file__).with_name('x5-latencia-worker.py')
spec = importlib.util.spec_from_file_location('x5_worker', PATH)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class ObserverTests(unittest.TestCase):
    def test_netem_is_scoped_to_a_container_pid_https_and_vm1(self):
        ns = ['nsenter', '-t', '1234', '-n']
        plan = worker.netem_plan(ns, 'eth1')
        self.assertTrue(all(args[:4] == ns for args in plan))
        self.assertIn('2000ms', plan[1])
        self.assertIn('192.168.145.129/32', plan[2])
        self.assertIn('443', plan[2])
        self.assertEqual(plan[2][-2:], ['flowid', '7a00:3'])
        self.assertEqual(plan[0][-16:], ['0']*16)

    def test_refuses_host_interfaces_and_missing_namespace(self):
        for ns, iface in [([], 'eth1'), (['nsenter', '-t', '0', '-n'], 'eth1'),
                          (['nsenter', '-t', '10', '-n'], 'ens37')]:
            with self.assertRaises(AssertionError): worker.netem_plan(ns, iface)

    def test_metric_parser_requires_all_three_measurements(self):
        text = 'bookstack_calls_in_flight 2.0\nbookstack_calls_limit 2.0\nbookstack_circuit_state 1.0\n'
        self.assertEqual(worker.metric_values(text)['bookstack_circuit_state'], 1)
        with self.assertRaises(AssertionError): worker.metric_values('bookstack_calls_limit 2.0\n')

    def test_log_parser_only_keeps_structured_resilience_records(self):
        rows = worker.parse_logs('noise\n{"message":"bookstack_circuit_open","request_id":"x"}\n'
                                 '{"message":"http_request"}\n{"invalid":true}\n')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['request_id'], 'x')

    def test_watchdog_and_manager_have_valid_python_syntax(self):
        ast.parse(worker.WATCHDOG)
        ast.parse(PATH.with_name('x5-perfil-manager.py').read_text(encoding='utf-8'))


if __name__ == '__main__': unittest.main()

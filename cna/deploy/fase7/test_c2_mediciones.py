import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('c2_bench', Path(__file__).with_name('c2-busqueda-worker.py'))
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
SUMMARY = '''Server Software:        nginx
Server Hostname:        192.168.145.129
Server Port:            443
SSL/TLS Protocol:       TLSv1.3,TLS_AES_256_GCM_SHA384
Document Path:          /v2/search?q=beta&entity_type=page
Concurrency Level:      10
Time taken for tests:   20.000 seconds
Complete requests:      1000
Failed requests:        0
Non-2xx responses:      200
Requests per second:    50.00 [#/sec] (mean)
Percentage of the requests served within a certain time (ms)
  50%      10
  95%      30
  99%      40
 100%      50 (longest request)
'''


class MeasurementTests(unittest.TestCase):
    def test_success_throughput_excludes_429(self):
        raw = 'LOG: Response code = 200\n'*800+'WARNING: Response code not 2xx (429)\n'*200+SUMMARY
        values, _ = bench.parse_ab(raw)
        self.assertEqual(values['http_200_rps'], 40)
        self.assertEqual(values['total_rps'], 50)
        self.assertEqual(values['http_codes'], {'200': 800, '429': 200})
        self.assertEqual(values['p95_ms'], 30)

    def test_does_not_estimate_success_rate_when_headers_are_missing(self):
        values, _ = bench.parse_ab('LOG: Response code = 200\n'*999+SUMMARY)
        self.assertFalse(values['status_count_matches_complete'])
        self.assertIsNone(values['http_200_rps'])

    def test_public_summary_drops_request_response_headers_and_body(self):
        raw = 'Cookie: private-session\nSet-Cookie: secret\nX-API-Key: hidden\n<html>private</html>\n'+SUMMARY
        clean = bench.public_summary(raw)
        for secret in ('private-session', 'secret', 'hidden', '<html>'):
            self.assertNotIn(secret, clean)

    def test_missing_summary_is_not_exposed_as_an_error_message(self):
        with self.assertRaisesRegex(AssertionError, 'no produjo un resumen'):
            bench.public_summary('X-API-Key: hidden\nnot a summary')

    def test_absent_non_2xx_is_zero(self):
        values, _ = bench.parse_ab('LOG: Response code = 200\n'*1000+SUMMARY.replace('Non-2xx responses:      200\n', ''))
        self.assertEqual(values['non_2xx'], 0)
        self.assertEqual(values['http_200_rps'], 50)

    def test_monitor_uses_process_basename_not_full_command_arguments(self):
        resource_spec = importlib.util.spec_from_file_location('c2_resource', Path(__file__).with_name('c2-recursos-nodo.py'))
        resource = importlib.util.module_from_spec(resource_spec)
        resource_spec.loader.exec_module(resource)
        fields = next(line.split('=', 1)[1].split() for line in resource.HTOPRC.splitlines() if line.startswith('fields='))
        self.assertNotIn('1', fields)  # COMM con argumentos, indice legacy de htop.
        self.assertIn('123', fields)   # PROC_COMM: nombre del proceso sin argumentos.


if __name__ == '__main__': unittest.main()

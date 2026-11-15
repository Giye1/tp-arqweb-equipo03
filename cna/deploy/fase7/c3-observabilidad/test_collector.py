import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('collector', Path(__file__).with_name('collector.py'))
collector = importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)


class MetricsTests(unittest.TestCase):
    def test_redis_distinguishes_waiting_from_unacked(self):
        metrics = collector.redis_metrics('export:jobs', [{'name': 'workers', 'pending': 2, 'lag': 7}])
        text = collector.encode(metrics).decode()
        self.assertIn('cna_redis_group_pending{consumer="workers",stream="export:jobs"} 2.0', text)
        self.assertIn('cna_redis_group_lag{consumer="workers",stream="export:jobs"} 7.0', text)

    def test_unknown_lag_and_missing_group_are_not_zero(self):
        for groups in ([], [{'name': 'workers', 'pending': 0, 'lag': None}]):
            with self.assertRaises(ValueError):
                collector.redis_metrics('export:jobs', groups)

    def test_worker_counter_histogram_and_replica_label_survive(self):
        raw = '# TYPE http_requests_total counter\nhttp_requests_total{code="200"} 8\n# TYPE latency_seconds histogram\nlatency_seconds_bucket{le="+Inf"} 2\nlatency_seconds_count 2\nlatency_seconds_sum 0.2\n'
        encoded = collector.encode(collector.add_worker_labels(raw, '10.0.1.9')).decode()
        self.assertIn('http_requests_total{code="200",worker="10.0.1.9"} 8.0', encoded)
        self.assertIn('latency_seconds_bucket{le="+Inf",worker="10.0.1.9"} 2.0', encoded)


if __name__ == '__main__':
    unittest.main(verbosity=2)

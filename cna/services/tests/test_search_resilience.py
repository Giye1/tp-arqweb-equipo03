"""Pruebas de fallos HTTP reales simulados, concurrencia y transiciones de circuito."""
from concurrent.futures import ThreadPoolExecutor
import io
import ssl
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError

from search_svc.bookstack import Reader, CircuitOpen, UpstreamBusy, UpstreamUnavailable


class ResilienceTests(unittest.TestCase):
    def reader(self, **options):
        values = dict(bookstack_ca='test-ca', bookstack_url='https://bookstack.local',
                      bookstack_token='do-not-log', api_timeout=1, api_max_attempts=3,
                      api_backoff_seconds=.5, api_concurrency=2, circuit_failures=2,
                      circuit_reset_seconds=10)
        values.update(options)
        with patch('search_svc.bookstack.ssl.create_default_context'):
            reader = Reader(SimpleNamespace(**values))
        reader.opener = Mock()
        reader._clock = Mock(return_value=100)
        reader._sleep = Mock()
        return reader

    @staticmethod
    def response():
        response = Mock()
        response.__enter__ = Mock(return_value=io.BytesIO(b'{"id":3}'))
        response.__exit__ = Mock(return_value=False)
        return response

    def test_timeout_retries_with_exponential_backoff_then_succeeds(self):
        r = self.reader()
        r.opener.open.side_effect = [URLError(TimeoutError()), TimeoutError(), self.response()]
        self.assertEqual(r.detail('page', 3, 'retry-test'), {'id': 3})
        self.assertEqual([call.args[0] for call in r._sleep.call_args_list], [.5, 1])
        self.assertEqual(r.opener.open.call_count, 3)
        self.assertTrue(all(c.kwargs['timeout'] == 1 for c in r.opener.open.call_args_list))
        self.assertEqual(r.snapshot()['in_flight'], 0)

    def test_exhaustion_opens_circuit_and_rejects_without_network(self):
        r = self.reader(circuit_failures=1)
        r.opener.open.side_effect = TimeoutError()
        with self.assertRaises(UpstreamUnavailable): r.ping('fail')
        self.assertEqual(r.opener.open.call_count, 3)
        with self.assertRaises(CircuitOpen): r.ping('rejected')
        self.assertEqual(r.opener.open.call_count, 3)
        self.assertEqual(r.snapshot()['state'], 'open')
        self.assertEqual(r.snapshot()['in_flight'], 0)

    def test_half_open_success_closes_and_restores_requests(self):
        r = self.reader(circuit_failures=1)
        r.opener.open.side_effect = TimeoutError()
        with self.assertRaises(UpstreamUnavailable): r.ping('fail')
        r._clock.return_value = 111
        r.opener.open.side_effect = None
        r.opener.open.return_value = self.response()
        self.assertEqual(r.get('/api/pages', 'probe'), {'id': 3})
        self.assertEqual(r.snapshot()['state'], 'closed')
        self.assertEqual(r.snapshot()['failures'], 0)

    def test_failed_half_open_probe_does_not_retry_and_reopens(self):
        r = self.reader(circuit_failures=1)
        r.opener.open.side_effect = TimeoutError()
        with self.assertRaises(UpstreamUnavailable): r.ping('fail')
        r._clock.return_value = 111
        before = r.opener.open.call_count
        with self.assertRaises(UpstreamUnavailable): r.ping('probe')
        self.assertEqual(r.opener.open.call_count-before, 1)
        self.assertEqual(r.snapshot()['state'], 'open')

    def test_concurrency_limit_rejects_without_waiting_for_busy_calls(self):
        r = self.reader()
        started, release = threading.Barrier(3), threading.Event()
        def blocking(*args, **kwargs):
            started.wait(timeout=3)
            if not release.wait(timeout=3): raise AssertionError('Test timed out')
            return self.response()
        r.opener.open.side_effect = blocking
        with ThreadPoolExecutor(max_workers=2) as pool:
            calls = [pool.submit(r.ping, 'blocked-'+str(i)) for i in range(2)]
            try:
                started.wait(timeout=3)
                self.assertEqual(r.snapshot()['in_flight'], 2)
                with self.assertRaises(UpstreamBusy): r.ping('excess')
                self.assertEqual(r.opener.open.call_count, 2)
            finally:
                release.set()
            for call in calls: call.result(timeout=3)
        self.assertEqual(r.snapshot()['in_flight'], 0)

    def test_missing_or_forbidden_content_still_returns_none_without_retry(self):
        for code in (403, 404):
            r = self.reader()
            r.opener.open.side_effect = HTTPError('https://bookstack.local', code, 'private', {}, None)
            self.assertIsNone(r.detail('page', 3, 'missing'))
            r.opener.open.assert_called_once()
            r._sleep.assert_not_called()
            self.assertEqual(r.snapshot()['failures'], 0)

    def test_permanent_http_error_does_not_retry_or_open_circuit(self):
        r = self.reader()
        r.opener.open.side_effect = HTTPError('https://bookstack.local', 401, 'private', {}, None)
        with self.assertRaisesRegex(RuntimeError, 'BookStack HTTP 401'): r.ping('bad-token')
        r.opener.open.assert_called_once()
        r._sleep.assert_not_called()
        self.assertEqual(r.snapshot()['state'], 'closed')

    def test_transient_http_503_retries(self):
        r = self.reader()
        r.opener.open.side_effect = [HTTPError('https://bookstack.local', 503, 'private', {}, None), self.response()]
        r.ping('http-retry')
        self.assertEqual(r.opener.open.call_count, 2)
        r._sleep.assert_called_once_with(.5)

    def test_certificate_error_is_not_retried_and_never_disables_tls(self):
        r = self.reader()
        r.opener.open.side_effect = URLError(ssl.SSLCertVerificationError('bad certificate'))
        with self.assertRaisesRegex(UpstreamUnavailable, 'TLS verification failed'): r.ping('tls')
        r.opener.open.assert_called_once()
        r._sleep.assert_not_called()

    def test_delayed_success_from_old_epoch_does_not_close_open_circuit(self):
        r = self.reader(circuit_failures=1)
        epoch, probe = r._admit('old')
        r._failure(epoch, probe, 'new-failure')
        r._success(epoch, 'late-success')
        self.assertEqual(r.snapshot()['state'], 'open')

    def test_invalid_json_in_half_open_reopens_instead_of_sticking(self):
        r = self.reader(circuit_failures=1)
        r.opener.open.side_effect = TimeoutError()
        with self.assertRaises(UpstreamUnavailable): r.ping('fail')
        r._clock.return_value = 111
        response = self.response()
        response.__enter__.return_value = io.BytesIO(b'invalid')
        r.opener.open.side_effect = None
        r.opener.open.return_value = response
        with self.assertRaisesRegex(UpstreamUnavailable, 'invalid JSON'): r.ping('probe')
        self.assertEqual(r.snapshot()['state'], 'open')
        self.assertEqual(r.snapshot()['in_flight'], 0)

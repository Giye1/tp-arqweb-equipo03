import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location('observe',Path(__file__).with_name('observar-correlacion-vm1.py'))
observe=importlib.util.module_from_spec(spec);spec.loader.exec_module(observe)


class CorrelationTests(unittest.TestCase):
    def test_different_request_ids_do_not_complete_operation(self):
        rows=[(1,dict(service=s,message=m,request_id='a' if s!='audit-svc' else 'b',
                      status=202,method='POST',path='/internal/webhooks/bookstack'))
              for s,m in observe.EXPECTED.items()]
        self.assertNotIn('audit-svc',observe.select(rows,'a'))

    def test_probe_or_http_log_is_not_event_processing(self):
        rows=[(1,dict(service='event-bridge',message='http_request',request_id='a')),
              (2,dict(service='gateway',message='http_request',request_id='a',status=401,
                      method='POST',path='/internal/webhooks/bookstack'))]
        self.assertEqual(observe.select(rows,'a'),{})

    def test_real_pipeline_events_match_without_rewriting_ids(self):
        rows=[(i,dict(service=s,message=m,request_id='same',status=202,method='POST',
                      path='/internal/webhooks/bookstack')) for i,(s,m) in enumerate(observe.EXPECTED.items())]
        self.assertEqual(set(observe.select(rows,'same')),set(observe.EXPECTED))


if __name__=='__main__':
    unittest.main(verbosity=2)

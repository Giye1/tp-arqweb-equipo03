import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('logs_agent',Path(__file__).with_name('logs-agent.py'))
agent=importlib.util.module_from_spec(spec); spec.loader.exec_module(agent)


class LogsTests(unittest.TestCase):
    def record(self):
        return {'timestamp':'2026-11-15T14:00:00+00:00','service':'gateway','level':'info',
                'request_id':'abc123','message':'http_request','status':401}

    def test_removes_tokens_payload_cookies_and_query(self):
        raw=dict(self.record(),token='private',cookie='private',payload={'secret':'private'},
                 path='/v2/search?token=private')
        clean=agent.sanitize(raw,'gateway')
        self.assertNotIn('private',json.dumps(clean))
        self.assertEqual(clean['path'],'/v2/search')
        self.assertEqual(clean['request_id'],'abc123')

    def test_rejects_wrong_service_and_redacts_free_text(self):
        self.assertIsNone(agent.sanitize(self.record(),'audit-svc'))
        self.assertEqual(agent.sanitize(dict(self.record(),message='secret token here'),'gateway')['message'],
                         'redacted_unclassified')

    def test_nanoseconds_and_timezone(self):
        a=agent.timestamp_ns('2026-11-15T14:00:00.123456789Z')
        b=agent.timestamp_ns('2026-11-15T11:00:00.123456790-03:00')
        self.assertEqual(b-a,1)

    def test_gateway_starts_at_end_and_waits_for_complete_line(self):
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/'gateway.log';file.write_text(json.dumps(self.record())+'\n')
            state={}
            self.assertEqual(agent.read_gateway(state,'arqwebserver',str(file)),[])
            with file.open('a') as stream:stream.write(json.dumps(self.record()))
            self.assertEqual(agent.read_gateway(state,'arqwebserver',str(file)),[])
            with file.open('a') as stream:stream.write('\n')
            self.assertEqual(len(agent.read_gateway(state,'arqwebserver',str(file))),1)

    def test_loki_batch_requires_ack(self):
        entries=[({'service':'gateway'},123,self.record())]
        with patch.object(agent,'build_opener') as factory:
            factory.return_value.open.return_value.__enter__.return_value.status=500
            with self.assertRaises(RuntimeError):agent.push(entries,'http://127.0.0.1:3100/loki/api/v1/push')
            request=factory.return_value.open.call_args.args[0]
            batch=json.loads(request.data)
            self.assertEqual(batch['streams'][0]['values'][0][0],'123')


if __name__=='__main__':
    unittest.main(verbosity=2)

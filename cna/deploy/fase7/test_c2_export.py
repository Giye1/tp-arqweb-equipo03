import ast
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


def module(name, filename):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(filename))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


controller = module('c2_export_controller', 'c2-export-controller.py')
manager = module('c2_export_manager', 'c2-export-manager.py')


class ExportBenchmarkTests(unittest.TestCase):
    def test_rates_are_normalized_by_actual_cohort_time(self):
        self.assertEqual(controller.completion_rate(50, 120), 25)
        self.assertEqual(controller.completion_rate(50, 30), 100)
        with self.assertRaises(AssertionError): controller.completion_rate(50, 0)

    def test_presigned_url_and_unknown_fields_are_never_exported(self):
        job = dict(job_id='test', state='done', created_at='a', updated_at='b', format='pdf',
                   file=dict(url='https://private/?secret-signature', size_bytes=700, content_type='application/pdf'),
                   api_key='do-not-print')
        public = controller.public_job(job)
        text = json.dumps(public)
        self.assertNotIn('secret-signature', text)
        self.assertNotIn('do-not-print', text)
        self.assertEqual(public['size_bytes'], 700)

    def test_worker_memory_changes_without_scaling_other_services(self):
        def service(name, memory, replicas=1):
            return dict(Spec=dict(Name=name, Mode=dict(Replicated=dict(Replicas=replicas)),
                        TaskTemplate=dict(Resources=dict(Limits=dict(MemoryBytes=memory*manager.MIB)))))
        services = [service('cna_export_worker',192), service('cna_postgres',256), service('cna_export',128)]
        self.assertEqual(manager.planned_memory(services,3)-manager.planned_memory(services,1),384*manager.MIB)
        self.assertEqual(manager.planned_memory(services,1),(192+256+128+96)*manager.MIB)

    def test_job_csv_and_json_preserve_cohort_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            result = dict(workers=3, run='test', jobs=[dict(job_id='one', request_id='r', state='done', format='pdf', size_bytes=700)])
            manager.save_result(folder,result)
            self.assertEqual(json.loads((folder/'workers-3-test.json').read_text())['jobs'][0]['job_id'],'one')
            self.assertIn('one,r,done,pdf', (folder/'workers-3-test.csv').read_text())

    def test_both_programs_parse_without_running_linux_actions(self):
        for filename in ('c2-export-controller.py','c2-export-manager.py'):
            ast.parse(Path(__file__).with_name(filename).read_text(encoding='utf-8'))


if __name__ == '__main__': unittest.main()

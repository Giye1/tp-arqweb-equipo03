import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('c2_auth', Path(__file__).with_name('c2-autenticar-worker.py'))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class NativePreparationTests(unittest.TestCase):
    def form(self, action='/login'):
        return '<form method="POST" action="'+action+'"><input type="hidden" name="_token" value="test-csrf">' \
               '<input name="email"><input type="password" name="password"></form>'

    def test_extracts_csrf_without_sending_credentials(self):
        self.assertEqual(module.login_form(self.form()), {'_token': 'test-csrf'})

    def test_refuses_foreign_destination_and_missing_csrf(self):
        with self.assertRaises(AssertionError): module.login_form(self.form('https://other.invalid/login'))
        with self.assertRaises(AssertionError): module.login_form(self.form().replace('_token', 'other'))

    def test_control_link_must_be_a_bookstack_search_result(self):
        self.assertTrue(module.has_control_result('<a href="'+module.EXPECTED_PAGE+'">Prueba</a>'))
        self.assertFalse(module.has_control_result('<input name="term" value="beta"><form action="/login"></form>'))
        self.assertFalse(module.has_control_result('<a href="https://other.invalid'+module.EXPECTED_PAGE+'">Prueba</a>'))

    def test_refuses_off_origin_redirect(self):
        from urllib.request import Request
        with self.assertRaises(RuntimeError):
            module.SameOrigin().redirect_request(Request(module.BASE+'/login'), None, 302, 'Found', {}, 'https://other.invalid/')


if __name__ == '__main__': unittest.main()

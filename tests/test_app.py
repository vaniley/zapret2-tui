import importlib.util
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

spec = importlib.util.spec_from_file_location('app', Path(__file__).resolve().parents[1] / 'zapret2-tui.py')
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class AppTests(unittest.TestCase):
    def setUp(self):
        backend = patch.object(app, 'WINDOWS', False)
        backend.start()
        self.addCleanup(backend.stop)

    def test_domain_validation(self):
        self.assertEqual(app.domain('Пример.РФ.'), 'xn--e1afmkfd.xn--p1ai')
        for value in ('https://example.com', 'a;touch x', '-bad.com', 'localhost'):
            with self.assertRaises(ValueError): app.domain(value)

    def test_apply_preserves_config_and_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app.ROOT, app.ZAPRET = base / 'sets', base / 'zapret'
            app.ZAPRET.mkdir()
            config = app.ZAPRET / 'config'
            config.write_text('OTHER=1\nNFQWS2_ENABLE=0\n')
            sets = [{'id': 'a', 'name': 'A', 'strategy': '1', 'domains': ['a.example']}, {'id': 'b', 'name': 'B', 'strategy': '2', 'domains': ['b.example']}]
            app.apply(sets)
            text = config.read_text()
            self.assertTrue(text.startswith('OTHER=1\n'))
            self.assertEqual(text.count(app.BEGIN), 1)
            self.assertLess(text.index('a.txt'), text.index('b.txt'))
            self.assertEqual((app.ROOT / 'lists/a.txt').read_text(), 'a.example\n')
            self.assertEqual((app.ZAPRET / 'config.tui-backup').read_text(), 'OTHER=1\nNFQWS2_ENABLE=0\n')
            app.apply(sets)
            self.assertEqual(config.read_text().count(app.BEGIN), 1)

    def test_empty_or_broken_configuration_is_not_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            app.ROOT, app.ZAPRET = Path(tmp) / 'sets', Path(tmp) / 'zapret'
            app.ZAPRET.mkdir()
            config = app.ZAPRET / 'config'
            config.write_text(app.BEGIN)
            with self.assertRaises(ValueError): app.apply([])
            with self.assertRaises(ValueError): app.apply([{'id':'a', 'name':'A', 'strategy':'1', 'domains':['a.example']}])
            self.assertEqual(config.read_text(), app.BEGIN)

if __name__ == '__main__': unittest.main()

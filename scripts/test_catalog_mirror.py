"""Synthetic tests for the publication mirror. All writes stay in a temporary directory."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
import catalog_mirror as mirror


class MirrorTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.cat = self.root / mirror.CATALOG
        self.reg = self.root / mirror.REGISTRY
        self.cat.parent.mkdir(parents=True)
        self.reg.parent.mkdir(parents=True)
        (self.root / 'assets/img/frames').mkdir(parents=True)
        self.reg.write_text('{}')
        row = dict.fromkeys(mirror.TEXT, '')
        row.update(brand='Test', type='Оправы', sku='Test-001', shapes=[], price=25,
                   boutiques=['moyka'], stock={'moyka':1,'petrovsky':0,'total':1})
        self.data = dict(products=[row], source='itigris-optima', totalProducts=1,
                         withPhotoCount=0, updatedAt='01.01.2027', boutiques={})
        self.original = json.dumps(self.data).encode()
        self.cat.write_bytes(self.original)

    def sync(self, data, download=None):
        mirror.sync(self.root, json.dumps(data).encode(), '01.01.2027', download)

    def test_exact_repeat(self):
        self.sync(self.data)
        self.assertEqual(self.original, self.cat.read_bytes())

    def test_invalid_inputs(self):
        for bad in [dict(sku='../outside'),dict(phone='123'),dict(price=-1),dict(model='<script>'),
                    dict(boutiques=[]),dict(pricesByBoutique={'moyka':[24]}),dict(stock={})]:
            feed = copy.deepcopy(self.data)
            feed['products'][0].update(bad)
            with self.assertRaises(ValueError):
                self.sync(feed)
        with self.assertRaises(ValueError):
            self.sync(dict(self.data, updatedAt='30.12.2026'))
        self.assertEqual(self.original,self.cat.read_bytes())

    def test_published_photo_only(self):
        self.data['withPhotoCount'] = 1
        self.data['products'][0]['photo'] = 'assets/img/frames/Test-001.jpg'
        with self.assertRaises(ValueError):
            self.sync(self.data, lambda *args: b'not an image')
        self.assertEqual(self.original,self.cat.read_bytes())
        self.sync(self.data, lambda *args: b'\xff\xd8\xfftest\xff\xd9')
        self.sync(self.data)
        self.assertEqual(json.loads(self.reg.read_text())['Test-001']['method'],'public-catalog-mirror')
        self.assertEqual(json.loads(self.cat.read_bytes()),self.data)


if __name__ == '__main__':
    unittest.main()

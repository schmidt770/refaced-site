"""Offline smoke tests. Run with the isolated libraries listed in DAILY.md."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import catalog_daily as d
import photo_daily as f


def row(kind,boutique,name):
    return dict(type=kind, brand='Example',model_raw=name,qty=1,boutique=boutique,price=10000,
                lens_type='',color="черный",material='ацетат',design='',rim_type='',size='',audience='')


class DailyTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base=Path(tmp.name)
        for obj,key,p in [(d,'STATE',base),(d,'CATALOG',base/'catalog.json'),
                          (d.provenance,'FRAMES_DIR',base/'images'),(d.provenance,'SOURCES_JSON',base/'registry.json')]:
            c=patch.object(obj,key,p)
            c.start()
            self.addCleanup(c.stop)
        d.provenance.FRAMES_DIR.mkdir()
        self.day=d.now().strftime('%d.%m.%Y')
        self.rows=[row(t,b,'TEST-000'+str(i)) for i,t in enumerate(d.sync.REPORT_TYPES) for b in d.BUCKETS]
        self.rows.append(dict(self.rows[0],brand='Safilo'))
        self.rows.append(dict(self.rows[0],brand='Test (винтаж)'))
        self.rows.append(dict(self.rows[0],brand='Test Vintage'))
        self.rows[1]['price']=11000
        self.rows.append(dict(self.rows[1],price=12000))
        self.cat,_=d.inventory(dict(products=[]),self.rows,self.day,{})
        d.save(d.CATALOG,self.cat)

    def test_inventory(self):
        self.assertEqual(self.cat['totalProducts'],2)
        p=d.index(self.cat['products'])['TEST-0000']
        self.assertEqual(p['stock'],dict(moyka=1,petrovsky=2,total=3))
        self.assertEqual(p['pricesByBoutique'],dict(moyka=[10000],petrovsky=[11000,12000]))
        with patch.object(d,'reports',return_value=self.rows):
            d.refresh(self.day)
            self.assertEqual(d.load(d.STATE/'queue.json'),{})
            records=list((d.STATE/'history').glob('*/*-inventory.json'))
            self.assertEqual(len(records),1)
            data=d.load(records[0])
            self.assertEqual(data['summary']['price_changes'],0)
            self.assertNotIn('TEST-0000',json.dumps(data))

    def test_reject_partial_or_invalid(self):
        raw=d.CATALOG.read_bytes()
        for bad in [self.rows[1:], self.rows[:2], [], self.rows+[dict(self.rows[0],price=0)],
                    self.rows+[dict(self.rows[0],color='серый')]]:
            with patch.object(d,'reports',return_value=bad):
                with self.assertRaises(ValueError):
                    d.refresh(self.day)
            self.assertEqual(raw,d.CATALOG.read_bytes())

    def test_new_and_returning(self):
        self.rows.extend(row('Оправы','moyka','OTHER-00'+str(i)) for i in range(3))
        initial,_=d.inventory(self.cat,self.rows,self.day,{})
        d.save(d.CATALOG,initial)
        incoming=self.rows+[row('Оправы','moyka','NEW-001')]
        with patch.object(d,'reports',return_value=incoming):
            d.refresh(self.day)
            f.process(d,self.day)
            d.refresh(self.day)
            self.assertEqual(d.load(d.STATE/'queue.json')['NEW-001']['attempts'],1)
        with patch.object(d,'reports',return_value=self.rows):
            d.refresh(self.day)
            self.assertEqual(d.load(d.STATE/'queue.json'),{})

    def test_publish_and_repeat(self):
        import io
        from PIL import Image
        image=io.BytesIO()
        Image.new('RGB',(800,410),'grey').save(image,format='JPEG')
        new=dict(row('Оправы','moyka','I03 BM'),brand="Kuboraum")
        with patch.object(d,'reports',return_value=self.rows+[new]):
            d.refresh(self.day)
            rec={'page':f.KUB+'/masks/i03-black-matt/','image':f.KUB+'/wp-content/uploads/I03-BM-1.jpg','proof':'test'}
            with patch.object(f,'kub_index',return_value={}),patch.object(f,'kub',return_value=(rec,'exact')),patch.object(f,'get',return_value=image.getvalue()):
                f.process(d,self.day)
            image_path=d.provenance.frame_path('I03_BM')
            self.assertTrue(image_path.exists())
            d.refresh(self.day)
            self.assertEqual(d.load(d.CATALOG)['withPhotoCount'],1)
            self.assertEqual(d.load(d.STATE/'queue.json'),{})
            self.assertEqual(d.load(d.provenance.SOURCES_JSON)['I03_BM']['page'],rec['page'])

    def test_exact_only(self):
        p=dict(brand='Matsuda',modelRaw='M1035 DTO',type='Оправы',size='54-20-145',color='черепаховый',material='-',lens='')
        r=dict(source='https://www.matsuda.com',vendor='Matsuda',title='M1035',var_title='Dark Tortoise / Clear Lens / 54-20-145',
               handle='m1035-rx',var_sku='M1035.RX.DTO.54',img='https://cdn.shopify.com/a.jpg',kind='Optical',tags='')
        self.assertTrue(f.exact(p,r))
        for change in [dict(color='черный'),dict(brand='Other'),dict(modelRaw='M1035 DT'),dict(size='55'),dict(type='Солнцезащитные очки')]:
            self.assertFalse(f.exact(dict(p,**change),r))
        self.assertFalse(f.exact(p,dict(r,source='https://retailer.invalid')))
        for u in ['http://cdn.shopify.com/a','https://cdn.shopify.com.example.org','https://localhost','https://127.0.0.1']:
            self.assertFalse(f.allowed(u))

if __name__=='__main__':unittest.main()

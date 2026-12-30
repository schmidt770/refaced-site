"""Manufacturer-only search. Fuzzy results and incomplete evidence never auto-publish."""
from __future__ import annotations
from collections import Counter, defaultdict
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import ssl
import tempfile
import time
from urllib.parse import quote
from urllib.parse import urlparse
from urllib.request import build_opener, HTTPRedirectHandler, Request

from PIL import Image
import fetch_photos as search

search.SSL_CTX = ssl.create_default_context()
Image.MAX_IMAGE_PIXELS = 16_000_000
OFFICIAL = {b.casefold():(u,n) for b,u,n in search.OFFICIAL_BRAND_STORES}
OFFICIAL['maison margiela mm6']=OFFICIAL['retrosuperfuture']
KUB = 'https://www.kuboraum.com'
HOSTS = {urlparse(x[0]).hostname for x in OFFICIAL.values()} | {'www.kuboraum.com','cdn.shopify.com'}
HOSTS |= {'mykita.com','www.mykita.com'}
HOSTS |= {x[4:] for x in HOSTS if x.startswith('www.')}
ALIAS={'kaleos eyehunters':{'kaleos','kaleoseyehunters'},'cazal':{'opcouturebrillengmbh','cazal'},
       'maison margiela mm6':{'mm6','mm6maisonmargiela'},'retrosuperfuture':{'retrosuperfuture','superbyretrosuperfuture'}}
COLOR={'black':'черный','nero':'черный','noir':'черный','grey':'серый','gray':'серый','gunmetal':'серый',
       'silver':'серебряный','gold':'золотой','golden':'золотой','havana':'черепаховый',
       'tortoise':'черепаховый','tortoiseshell':'черепаховый','brown':'коричневый','blue':'синий',
       'pink':'розовый','khaki':'хаки','red':'красный','green':'зеленый','yellow':'желтый','purple':'фиолетовый',
       'white':'белый','orange':'оранжевый','crystal':'прозрачный','beige':'бежевый'}
def norm(s):
    return re.sub(r'[^a-z0-9а-я]', '', s.lower().replace("ё","е"))


def allowed(url):
    p=urlparse(url)
    return p.scheme=='https' and p.hostname in HOSTS and p.netloc==p.hostname


class OfficialOnly(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not allowed(newurl) or urlparse(req.full_url).hostname.removeprefix('www.') != urlparse(newurl).hostname.removeprefix('www.'):
            raise ValueError('external redirect')
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def get(url,limit=12_000_000):
    if not allowed(url):
        raise ValueError('unknown source')
    req=Request(url,headers={'User-Agent':'REFACED/1.0 (+https://refaced.ru/)'})
    with build_opener(OfficialOnly()).open(req,timeout=12) as res:
        data=res.read(limit+1)
        if len(data)>limit:
            raise ValueError('oversize')
        return data


def shopify(store,deadline):
    base,pages=store
    for page in range(1,pages+1):
        if time.monotonic()>deadline:
            raise TimeoutError
        prods=json.loads(get(f'{base}/products.json?limit=250&page={page}'))['products']
        for p in prods:
            vs=p.get('variants') or []
            img=(p.get('images') or [{}])[0].get('src','')
            tags=p.get('tags') or []
            tags=' '.join(tags) if isinstance(tags,list) else str(tags)
            for v in vs:
                url=(v.get('featured_image') or {}).get('src','') or (img if len(vs)==1 else '')
                if not url or not allowed(url) or urlparse(url).hostname not in (urlparse(base).hostname,'cdn.shopify.com'):
                    continue
                handle=p.get('handle') or ''
                if not re.fullmatch(r'[\w-]+',handle):
                    continue
                yield dict(title=p.get('title') or '',vendor=p.get('vendor') or '',source=base,
                           page=base+'/products/'+handle+'?variant='+str(int(v['id'])),handle=handle,img=url,
                           var_sku=v.get('sku') or '',var_title=v.get('title') or '',tags=tags,
                           kind=p.get('product_type') or '',multi_variant=len(vs)>1)
        if len(prods)<250:
            break
        time.sleep(.5)


def colors(text):
    words=re.findall('[a-z]+',re.sub(r'gun[ -]metal','gunmetal',text.lower()))
    return {COLOR[w] for w in words if w in COLOR}


def consistent(p,frame,is_sun,lens,material,size):
    expected=set(map(norm,p['color'].split(',')))
    actual=colors(frame)
    if not actual or expected!=actual or is_sun!=(p['type']=='Солнцезащитные очки'):
        return False
    if p['size']:
        dims=re.findall(r'\d+',p['size'])
        if not dims or re.findall(r'\d+',size)[:len(dims)]!=dims:
            return False
    if p['material'] not in ('','-'):
        mats={'acetate':'ацетат','metal':'металл','titanium':'титан','wood':'дерево','leather':'кожа'}
        if set(p['material'].split(','))!={mats[w] for w in re.findall('[a-z]+',material.lower()) if w in mats}:
            return False
    if is_sun:
        if not lens or re.search('clear|demo|optical',lens,re.I):return False
        styles={'градиент':r'grad(?:ient|ual)|dégradé','зеркальные':r'mirror','поляризационные':'polari[sz]','фотохромная':'photochrom'}
        actual={k for k,pat in styles.items() if re.search(pat,lens,re.I)}
        if set(p['lens'].split(','))!=(actual or {'однотонные'}):return False
    return True


def exact(p,r):
    b=p['brand'].casefold()
    if b not in OFFICIAL or r['source']!=OFFICIAL[b][0] or norm(r['vendor']) not in ALIAS.get(b,{norm(b)}):
        return False
    model=p['modelRaw'].strip()
    if '+' in model or not r['var_sku'] or not r['img']:return False
    code=r['var_sku'].upper().strip()
    title,variant,tags=r['title'],r['var_title'],r['tags']
    info=' '.join([r.get('kind',''),tags,r['handle']])
    opt=bool(re.search(r'\b(optical|optics|rx|eyeglasses|optique)\b',info,re.I))
    sun=bool(re.search(r'\b(sun|sunglasses|solar)\b',info,re.I))
    frame=variant.split('/')[0]
    lens=variant.split('/')[1] if '/' in variant else ''
    size=variant.split('/')[-1]
    material=' '.join(re.findall(r'\bMaterial[_: -]+([a-zA-Z+&-]+)',tags,re.I))
    if b=='matsuda':
        m=re.fullmatch(r'([A-Z0-9-]+)\.(RX|SUN)\.([A-Z0-9-]+)\.(\d+)',code)
        if not m or norm(m[1])!=norm(title):return False
        sun=m[2]=='SUN'
        if opt and sun or not sun and re.search(r'\bsun\b',info,re.I):return False
        opt=not sun
        if norm(model) not in {norm(m[1]+s+m[3]+d) for s in (['','SG'] if sun else ['']) for d in ('',m[4])}:return False
        if opt and 'clear' not in lens.lower():return False
    elif b=='cazal':
        m=re.fullmatch(r'Mod\.?\s*(\d+)\s+col\.?\s*(\d{3})',model,re.I)
        if not m or norm(title)!='mod'+m[1] or not re.match(m[2]+r'\b',variant) or m[1]+m[2] not in code:return False
    elif b in ('maison margiela mm6','retrosuperfuture'):
        m=re.fullmatch(r'([A-Z0-9]{3})\s+(Lunettes|Numero)\s+(\d+)(?:\s+([\w-]+))?',model,re.I)
        if not m or m[1].upper()!=code or not re.match(r'^'+m[2]+r'\s+'+m[3]+r'\b',title,re.I):return False
        frame=' '.join(re.findall(r'\bColor[_: -]+([\w+-]+)',tags,re.I))
        if m[4] and not (m[4].lower() in title.lower().split() or (colors(m[4]) and colors(m[4])==colors(frame))):return False
    elif b=='lespecs':
        m=re.fullmatch(r'(.+?)\s+(\d{7})',model)
        if not m or not re.fullmatch('[A-Z]{0,4}'+m[2],code) or norm(m[1])!=norm(title):return False
    else:
        if len(norm(model))<5 or norm(model)!=norm(code):return False
    return opt!=sun and consistent(p,frame,sun,lens,material,size)


def match(p,records):
    pool=[r for r in records if exact(p,r)]
    if len(pool)==1 and sum(r['img']==pool[0]['img'] for r in records)==1:
        r=pool[0]
        return dict(image=r['img'],page=r['page'],proof=' | '.join([r['vendor'],r['title'],r['var_sku'],r['var_title'],r['kind'],r['tags']])[:750]),'exact'
    candidate=search.match_record_for_item(p,records)
    if candidate:return {'page':search.record_page(candidate)},'review'
    return {},'no_exact_variant'


def kub_index(sun):
    from bs4 import BeautifulSoup
    url=KUB+'/collections/'+('sun' if sun else 'optical')+'-mask/'
    soup=BeautifulSoup(get(url,24_000_000),'html.parser')
    links=defaultdict(set)
    for img in soup.select('a[href*="/masks/"] img[src]'):
        path=img['src']
        link=img.find_parent('a')['href']
        if not path.startswith(KUB+'/wp-content/uploads/') or not link.startswith(KUB+'/masks/'):continue
        name=Path(urlparse(path).path).name
        m=re.fullmatch(r'([A-Za-z0-9-]+)-1\.jpg',name,re.I)
        if m:links[norm(m[1])].add((link,path))
    return links


def kub(p,links):
    from bs4 import BeautifulSoup
    sun=p['type']=='Солнцезащитные очки'
    raw=p['modelRaw'].upper().strip()
    code=re.sub(r'\s+SG\s+',' ',raw) if sun else raw
    matches=links.get(norm(code),set())
    if len(matches)!=1:return {},'no_exact_variant'
    page,image=next(iter(matches))
    doc=BeautifulSoup(get(page),'html.parser')
    text=' '.join(' '.join(doc.stripped_strings).split())
    m=re.search(r'CODE: (.*?) MATERIAL: (.*?) COLOR: (.*?) LENS: (.*?) BRIDGE: (.*?) LENS WIDTH: (.*?) TEMPLE LENGTH: (\d+)',text)
    if m and m[1].upper()==code and (m[4].upper()=='CLEAR')!=sun and doc.find('img',src=image):
        frame=m[3].split(' TEMPLES COLOR:')[0]
        if consistent(p,frame,sun,m[4],m[2],' '.join((m[6],m[5],m[7]))):
            return dict(image=image,page=page,proof='Kuboraum | '+m[0][:480]),'exact'
    return {'page':page},'review'


def prepare(rec,folder):
    raw=get(rec['image'])
    with Image.open(io.BytesIO(raw),formats=('JPEG','PNG','WEBP')) as im:
        if im.width*im.height > 16_000_000 or im.width < 400 or im.height<160 or im.width<im.height*.8:
            raise ValueError('size')
        im.verify()
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        target=Path(temp)/'frame.jpg'
        digest=search.normalize_and_save_image(raw,target)
        if not digest:raise ValueError('bad image')
        return digest,target.read_bytes()


def mykita_candidate(p):
    """Use MYKITA's own search for the full model and colorway. Never publish alt text alone."""
    from bs4 import BeautifulSoup
    m=re.fullmatch(r'(.+?)[ ,]+(?:col\.?|c\.)\s*([a-z0-9]+)',p['model'],re.I)
    if not m:return {}
    model,color=m.groups()
    main='https://mykita.com'
    kind='prescription-glasses' if p['type']=='Оправы' else 'sunglasses'
    url=main+'/en/search?q='+quote(model,safe='')
    soup=BeautifulSoup(get(url),'html.parser')
    links={a['href'] for a in soup.select('a[href]') if a['href'].startswith('/en/'+kind+'/') and
           re.search(r'(?:/|-)'+re.escape(model.lower().replace(' ','-'))+'(?:-|/|$)',a['href'].lower())}
    if len(links)!=1:return {}
    page=main+next(iter(links))
    soup=BeautifulSoup(get(page),'html.parser')
    for img in soup.select('.detail-list-colours img[alt]'):
        alt=img['alt']
        if search.has_token(alt.lower(),model.lower()) and any(search.has_token(alt.lower(),c) for c in [color.lower(),color.zfill(3).lower()]):
            return {'page':page.split('?')[0]}
    return {}


def cached_candidates(d,items,keys):
    """A historical listing is only a lead. Never promote it to a verified image."""
    path=d.STATE/'catalog-candidates.json.gz'
    if not keys or not path.is_file():return {}
    brands={items[k]['brand'].casefold() for k in keys}
    if 'maison margiela mm6' in brands:brands.add('retrosuperfuture')
    with gzip.open(path,'rt',encoding='utf-8') as fp:
        pool={k:rows for k,rows in json.load(fp).items() if k in brands}
    return pool


def process(d,day):
    q=d.load(d.STATE/'queue.json',{})
    original=d.CATALOG.read_bytes()
    cat=json.loads(original)
    items=d.index(cat['products'])
    reg=d.provenance.load_sources()
    hashes={v.get('md5') for v in reg.values()}
    due=[k for k in q if k in items and not items[k]['photo'] and k not in reg and q[k]['next']<=time.time()]
    due.sort(key=lambda k:(q[k]['attempts'],items[k]['brand'],k))
    try:
        fallback=cached_candidates(d,items,due[:60])
    except Exception:
        fallback={}
    deadline=time.monotonic()+210
    cache={}
    published=0
    counts=Counter()
    for k in due[:60]:
        if time.monotonic()>deadline:break
        p=items[k]
        entry=q[k]
        brand=p['brand'].casefold()
        rec={}
        try:
            if brand=='kuboraum':
                key=p['type']=='Солнцезащитные очки'
                if key not in cache:
                    cache[key]=None
                    cache[key]=kub_index(key)
                if cache[key] is None:raise TimeoutError
                rec,status=kub(p,cache[key])
                if rec:time.sleep(.6)
            elif brand=='mykita':
                if cache.get(brand)=='limited':raise TimeoutError
                rec=mykita_candidate(p)
                status='review' if rec else 'no_exact_variant'
                time.sleep(.8)
            elif brand in OFFICIAL:
                key=OFFICIAL[brand]
                if key not in cache:
                    cache[key]=None
                    cache[key]=list(shopify(key,deadline))
                if not cache[key]:raise TimeoutError
                rec,status=match(p,cache[key])
            else:
                status='no_official_feed'
            if status=='exact' and entry.get('review_only'):status='review'
            if status=='exact':
                dest=d.provenance.frame_path(k)
                md5,data=prepare(rec,d.STATE)
                if md5 in hashes or dest.exists() or dest.is_symlink():
                    status='duplicate_or_existing'
                else:
                    d.check(d.CATALOG.read_bytes()==original and d.identity(p)==entry['identity'],'catalog changed')
                    record=dict(rec,source='official',method='manufacturer:strict-variant-v1',status='verified',
                                md5=md5,sha256=hashlib.sha256(data).hexdigest(),rights='not_documented',
                                verified_at=d.now().date().isoformat(),identity=d.identity(p))
                    d.save(dest,data,True)
                    reg[k]=record
                    d.save(d.provenance.SOURCES_JSON,reg)
                    p['photo']=d.provenance.verified_photo(k,reg)
                    d.check(bool(p['photo']),'missing image')
                    hashes.add(md5)
                    del q[k]
                    published+=1
                    status='published'
        except Exception as exc:
            if getattr(exc,'code',None)==429:
                if brand=='mykita':cache[brand]='limited'
                status='rate_limited'
            else:
                status='source_error_'+type(exc).__name__
        if k in q and not rec.get('page'):
            try:
                pool=fallback.get(brand,[])
                if brand=='maison margiela mm6':
                    pool=[r for r in fallback.get('retrosuperfuture',[]) if norm(r['vendor'])=='mm6']
                choice=search.match_record_for_item(p,pool)
                if choice:
                    entry['cachedCandidate']=search.record_page(choice)
                    if status=='no_official_feed':status='cached_candidate_only'
            except Exception:
                pass
        counts[status]+=1
        if k in q:
            entry['attempts']+=1
            entry['status']=status
            entry['next']=int(time.time())+(6*86400 if entry['attempts']>=3 else 20*3600)
            if rec.get('page'):entry['candidate']=rec['page']
    if published:
        d.check(d.CATALOG.read_bytes()==original,'catalog changed')
        d.sync.sort_products(cat['products'])
        cat['withPhotoCount']=sum(bool(p['photo']) for p in cat['products'])
        d.save(d.CATALOG,cat,True)
    result=dict(date=day,attempted=sum(counts.values()),published=published,counts=counts,waiting=len(q),
                retry=any(x['next']<=time.time() for x in q.values()))
    d.save(d.STATE/'queue.json',q)
    d.save(d.STATE/'photos.json',result)
    print(json.dumps(result),flush=True)

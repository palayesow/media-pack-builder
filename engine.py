import csv, io, re, json, zipfile, html, time
from urllib.parse import urlparse
import requests
import threading
from functools import lru_cache
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from PIL import Image

API = 'https://commons.wikimedia.org/w/api.php'
USER_AGENT = 'MediaPackBuilder/1.1 (https://github.com/palayesow/media-pack-builder)'
_lock = threading.Lock()
_next = 0.0
class RateLimited(RuntimeError): pass

def request(url, **kwargs):
    global _next
    with _lock:
        for attempt in range(3):
            wait = _next - time.monotonic()
            if wait > 90: raise RateLimited('Wikimedia demande une pause prolongée. Réessayez plus tard.')
            time.sleep(max(0, wait))
            r = requests.get(url, headers={'User-Agent':USER_AGENT}, **kwargs)
            _next = time.monotonic() + 2.0
            if r.status_code not in (429, 503): return r
            raw = r.headers.get('Retry-After','')
            try: delay = float(raw)
            except ValueError:
                try: delay = (parsedate_to_datetime(raw)-datetime.now(timezone.utc)).total_seconds()
                except Exception: delay = 15 * (2**attempt)
            _next = time.monotonic() + max(2,delay)
            r.close()
        raise RateLimited('Wikimedia limite les requêtes. Les résultats déjà obtenus sont conservés.')

def api(params):
    with request(API, params={'format':'json', **params}, timeout=40) as r:
        r.raise_for_status()
        d = r.json()
    if 'error' in d: raise RuntimeError(str(d['error']))
    return d

def info(p):
    a=p.get('imageinfo',[{}])[0]; m=a.get('extmetadata',{})
    get=lambda k: html.unescape(re.sub('<[^>]+>','',str(m.get(k,{}).get('value','')))).strip()
    return dict(title=p['title'],url=a.get('url',''),source=a.get('descriptionurl',''),license=get('LicenseShortName'),license_url=get('LicenseUrl'),author=get('Artist'),credit=get('Credit'),width=a.get('width',0),height=a.get('height',0),mime=a.get('mime',''),description=get('ImageDescription')[:600])

def eligible(a):
    return a['mime'] in ('image/jpeg','image/png','image/webp','image/tiff') and bool(re.fullmatch(r'(?:Public domain|CC0(?: 1\.0)?|CC BY(?:-SA)? [1-4]\.0)',a['license'],re.I))

@lru_cache(maxsize=512)
def search_images(query,limit=5):
    params={'action':'query','prop':'imageinfo','iiprop':'url|size|mime|extmetadata'}
    if query.startswith('File:'): params.update(titles=query,redirects=1)
    else: params.update(generator='search',gsrsearch=query,gsrnamespace=6,gsrlimit=limit)
    d=api(params)
    return [a for p in sorted(d.get('query',{}).get('pages',{}).values(),key=lambda x:x.get('index',999)) if eligible(a:=info(p))]

def build_pack(selections):
    out=io.BytesIO(); records=[]; used=set()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        for row,title in selections:
            rec={'row':row,'title':title,'status':'failed'}
            try:
                a=search_images(title,1)[0]; rec.update(a)
                if urlparse(a['url']).hostname!='upload.wikimedia.org' or not a['url'].startswith('https://'): raise ValueError('URL non autorisée')
                b=bytearray()
                with request(a['url'],timeout=60,stream=True,allow_redirects=False) as r:
                    if r.status_code!=200: raise RuntimeError(f'HTTP {r.status_code}')
                    for chunk in r.iter_content(65536):
                        b.extend(chunk)
                        if len(b)>40*1024*1024: raise ValueError('Image trop volumineuse')
                with Image.open(io.BytesIO(b)) as im:
                    fmt=im.format; im.verify()
                ext={'JPEG':'jpg','PNG':'png','WEBP':'webp','TIFF':'tif'}[fmt]
                stem=re.sub(r'[^\w-]+','_',title[5:].rsplit('.',1)[0]).strip('_')[:100]
                base=f'{row:02d}_{stem}'; name=f'{base}.{ext}'; n=2
                while name in used: name=f'{base}_{n}.{ext}'; n+=1
                used.add(name); z.writestr(name,b); rec.update(status='ok',filename=name)
            except Exception as e: rec['error']=str(e)
            records.append(rec); time.sleep(.5)
        z.writestr('sources.json',json.dumps(records,ensure_ascii=False,indent=2))
        buf=io.StringIO(); w=csv.DictWriter(buf,fieldnames=['row','filename','title','status','source','url','license','license_url','author','credit','error'],extrasaction='ignore'); w.writeheader(); w.writerows(records)
        z.writestr('sources.csv',buf.getvalue().encode('utf-8-sig'))
    return out.getvalue(),records

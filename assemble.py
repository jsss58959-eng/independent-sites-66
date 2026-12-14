"""Rebuild independent static websites. Requires only Python 3.10+."""
import argparse
import base64
import csv
import hashlib
import io
import json
import lzma
from pathlib import Path
import re
import zipfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
def digest(data):
    return hashlib.sha256(data).hexdigest()

def unpack(lines):
    return base64.b64decode(''.join(lines),validate=True)

def decode():
    data=json.loads((ROOT/'editions.json').read_text(encoding='utf-8'))
    packet=lzma.decompress(unpack(data['data']))
    assert digest(packet)==data['sha256']
    data=json.loads(packet)
    sites=data['sites']
    blobs={k:unpack(v) for k,v in data['blobs'].items()}
    art={}
    for group in sorted(ROOT.glob('travel-*.json')):
        art.update(json.loads(group.read_text(encoding='utf-8')))
    assert len(sites)==len(art)==66
    assert len({s['host'] for s in sites})==len({s['keyword'] for s in sites})==66
    assert len({s['layout'] for s in sites})==66
    for i,s in enumerate(sites):
        blobs[s['files']['assets/cover.webp']]=unpack(art[str(i)])
    assert all(digest(v)==k for k,v in blobs.items())
    return sites,blobs

def make_zip(items):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=7) as archive:
        for name,raw in items:
            entry=zipfile.ZipInfo(name,(2026,12,15,0,0,0))
            entry.external_attr=0o100644<<16
            method=zipfile.ZIP_STORED if name.endswith(('.webp','.woff','.zip')) else zipfile.ZIP_DEFLATED
            archive.writestr(entry,raw,compress_type=method,compresslevel=7 if method==zipfile.ZIP_DEFLATED else None)
    result=buf.getvalue()
    with zipfile.ZipFile(io.BytesIO(result)) as check:
        assert not check.testzip()
    return result

def render(s,blobs,host,google,bing):
    files={}
    old='https://'+s['host']+'/'
    base='https://'+host+'/'
    tags=''
    for key,token in [('google-site-verification',google),('msvalidate.01',bing)]:
        if token:
            if not re.fullmatch(r'[A-Za-z0-9_=.-]{1,256}',token): raise ValueError('Use only the public verification tag value.')
            tags+='<meta name="'+key+'" content="'+token+'">'
    for f,h in s['files'].items():
        assert re.fullmatch(r'[\w./-]+',f) and not f.startswith('/') and '..' not in f
        raw=blobs[h]
        if f.endswith(('.txt','.html','.xml')):
            text=raw.decode('utf-8').replace(old,base)
            if f=='index.html':text=text.replace('</head>',tags+'</head>')
            raw=text.encode()
        files[f]=raw
    urls=[]
    for file in files:
        if file.endswith('index.html'):
            page=files[file].decode()
            url=base+file.removesuffix('index.html')
            assert f'<link rel="canonical" href="{url}">' in page
            assert f'content="{url}"' in page and '<h1>' in page
            assert 'application/ld+json' in page and 'http-equiv="refresh"' not in page
            urls.append(url)
            for a in re.findall('<a [^>]+>',page):
                if 'href="http' in a:assert 'target="_blank"' in a and 'rel="noopener nofollow"' in a
    assert len(urls)==4 and sorted(urls)==sorted(loc.text for loc in ET.fromstring(files['sitemap.xml']).iter() if loc.tag.endswith('}loc'))
    assert (base+'sitemap.xml').encode() in files['robots.txt']
    assert {'.nojekyll','404.html','assets/client.js','assets/cover.webp','assets/style.css'}<=set(files)
    return files

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--site',help='Keyword slug, for example kakobuy-qc')
    p.add_argument('--owner',help='Actual GitHub username or organization')
    p.add_argument('--google',default='',help='Public Google verification meta tag value')
    p.add_argument('--bing',default='',help='Public Bing verification meta tag value')
    p.add_argument('--out',type=Path,default=Path('output'))
    args=p.parse_args()
    if bool(args.site)!=bool(args.owner) or ((args.google or args.bing) and not args.owner):
        p.error('Supply --site and --owner together.')
    if args.owner and not re.fullmatch('[a-zA-Z0-9]+(-[a-zA-Z0-9]+)*',args.owner):
        p.error('Invalid owner name')
    if args.owner and len(args.owner)>39:p.error('Owner name too long')
    sites,blobs=decode()
    if args.site:
        sites=[s for s in sites if s['host']==args.site+'.github.io']
        if len(sites)!=1:p.error('Site ID not found')
    if args.out.exists():p.error('Select an unused output path with --out')
    out=args.out
    out.mkdir(parents=True)
    packed=out/'downloads'
    packed.mkdir()
    record=io.StringIO()
    rows=csv.writer(record)
    rows.writerow(['Keyword','Host','Address type','ZIP file','Topic','Tool','Cover','SHA-256'])
    for s in sites:
        host=args.owner.lower()+'.github.io' if args.owner else s['host']
        files=render(s,blobs,host,args.google,args.bing)
        folder=out/'source'/host
        for name,raw in files.items():
            f=folder/name
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(raw)
        archive=make_zip(sorted(files.items()))
        name=host+'.zip'
        (packed/name).write_bytes(archive)
        rows.writerow([s['keyword'],host,'Provided owner' if args.owner else 'Proposed only',name,s['topic'],s['feature'],s['art'],digest(archive)])
    (packed/'Sites.csv').write_bytes(record.getvalue().encode('utf-8-sig'))
    if not args.site:
        group=[(f.name,f.read_bytes()) for f in sorted(packed.iterdir())]
        (packed/'Standalone-66.zip').write_bytes(make_zip(group))
    print('Verified',len(sites),'separate websites with',4*len(sites),'indexable pages.')
    print('No ownership, publication or search submission is implied.')
if __name__=='__main__':main()


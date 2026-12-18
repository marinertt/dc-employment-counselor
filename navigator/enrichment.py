"""Bounded public source retrieval. Evidence stays separate from fixture facts."""
import asyncio
import io
import ipaddress
import re
import socket
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

MAX_BYTES = 8 * 1024 * 1024
HOSTS = {'perscholas.org', 'www.perscholas.org', 'www.udc.edu', 'udc.edu', 'docs.udc.edu', 'dcworks.dc.gov'}

class SourceError(ValueError):
    pass


def key(text):
    return ' '.join(re.findall(r'[a-z0-9]+', text.casefold()))


def short(text, limit=65):
    words=' '.join(text.split()).split()
    return ' '.join(words[:limit])+(' …' if len(words)>limit else '')


def allowed(url):
    try:
        p=urlsplit(url)
        return p.scheme=='https' and p.hostname in HOSTS and not p.username and not p.password and p.port in (None,443)
    except ValueError:
        return False


async def validate_url(url):
    try:
        if not allowed(url): raise SourceError('SOURCE_NOT_ALLOWED: source address is not supported.')
        addresses=await asyncio.to_thread(socket.getaddrinfo,urlsplit(url).hostname,443,type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise SourceError('SOURCE_NOT_ALLOWED: source must have a public internet address.')
    except (OSError,ValueError) as exc:
        if isinstance(exc,SourceError):raise
        raise SourceError('SOURCE_UNAVAILABLE: could not resolve the provider website.') from None


async def download(client,url):
    for _ in range(4):
        await validate_url(url)
        async with client.stream('GET',url) as response:
            if response.status_code in (301,302,303,307,308):
                location=response.headers.get('location')
                if not location:raise SourceError('SOURCE_UNAVAILABLE: source redirect has no destination.')
                url=urljoin(url,location)
                continue
            if response.status_code in (401,403,429):
                raise SourceError('ACCESS_DENIED: provider did not allow retrieval. You can still visit the source yourself.')
            if response.status_code!=200:
                raise SourceError('SOURCE_UNAVAILABLE: provider page could not be retrieved.')
            data=bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data)>MAX_BYTES:raise SourceError('SOURCE_TOO_LARGE: document exceeds the download limit.')
            return bytes(data),response.headers.get('content-type',''),url
    raise SourceError('SOURCE_UNAVAILABLE: too many source redirects.')


def html_details(data,url,record):
    soup=BeautifulSoup(data,'html.parser')
    title=(soup.title.get_text(' ',strip=True) if soup.title else '')
    if re.search(r'just a moment|verify (?:you are|you.re) human|captcha',title,re.I):
        raise SourceError('ACCESS_DENIED: the source requires a browser check. Visit the source yourself.')
    for node in soup(['script','style','nav','footer','noscript','form','svg']):node.decompose()
    root=soup.find('main') or soup.find('article') or soup.body or soup
    h1=root.find('h1')
    course_scope=bool(h1 and key(h1.get_text())==key(record['title']))
    scope='course' if course_scope else 'provider'
    blocks=root.find_all(['h1','h2','h3','h4','p','li','tr','address'])
    if h1 and h1 in blocks:blocks=blocks[blocks.index(h1):]
    evidence=[]; links=[]; follow=None
    def add(label,text,kind=scope):
        value=short(text)
        if value and not any(x['text']==value for x in evidence):
            evidence.append(dict(label=label,text=value,scope=kind,url=url))
    # Prefer a course's actual detail link over a provider overview.
    for a in root.find_all('a',href=True):
        target=urljoin(url,a['href']);text=a.get_text(' ',strip=True)
        if not allowed(target):continue
        if key(text)==key(record['title']) and target!=url and not course_scope:
            follow=target
        if re.search(r'apply|enroll|admission|eligib|assessment|flyer|requirements|learn more',text,re.I):
            if not any(x['url']==target for x in links):links.append(dict(label=short(text,12),url=target))
    # UDC shares one page between many programs: only use the matching pathway.
    if urlsplit(url).hostname in ('www.udc.edu','udc.edu'):
        item=next((n for n in root.find_all('li') if key(n.get_text())==key(record['title'])),None)
        heading=item.find_previous('h3') if item else None
        if heading:
            scope='pathway'
            selected=[]
            for node in heading.next_elements:
                if getattr(node,'name',None)=='h3':break
                if getattr(node,'name',None) in ('p','li','h4'):selected.append(node)
                if getattr(node,'name',None)=='a' and node.get('href') and re.search('flyer',node.get_text(),re.I):
                    target=urljoin(url,node['href'])
                    if allowed(target):follow=target
            add('Pathway',heading.get_text(' ',strip=True),'pathway')
            for node in selected:
                if node.name=='p':add('Pathway overview',node.get_text(' ',strip=True),'pathway')
        else:add('Provider overview',next((b.get_text(' ',strip=True) for b in blocks if b.name=='p'),'Provider page; course-specific details were not identified.'),'provider')
    else:
        intro=next((b.get_text(' ',strip=True) for b in blocks if b.name=='p' and len(b.get_text())>70),'')
        if intro:add('Overview',intro)
        labels={'length':'Duration','certifications':'Credentials','requirements':'Entry requirements','course level':'Course level','time commitment':'Schedule'}
        for heading in root.find_all(['h2','h3','h4']):
            name=key(heading.get_text(' ',strip=True))
            label=labels.get(name)
            if not label:continue
            text=[]
            for node in heading.next_elements:
                if getattr(node,'name',None) in ('h1','h2','h3','h4'):break
                if getattr(node,'name',None) in ('p','li'):text.append(node.get_text(' ',strip=True))
            if text:add(label,' '.join(text))
        if course_scope:
            # A multi-campus page must not lend another location's schedule to this record.
            location='national capital region' if 'national-capital-region' in (record['source'].get('url') or '') else None
            if location:
                heading=next((h for h in root.find_all(['h2','h3','h4']) if key(h.get_text()).endswith(location) and 'upcoming' in key(h.get_text())),None)
                if heading:
                    table=heading.find_next('table')
                    if table:add('National Capital Region class schedule',table.get_text(' ',strip=True),'course_location')
        else:
            for b in blocks:
                text=b.get_text(' ',strip=True)
                if b.name=='p' and re.search(r'prerequisite|hours per week|income requirements|tuition|no.cost',text,re.I):
                    add('Provider information',text,'provider')
                    if len(evidence)>=3:break
    return dict(title=title or record['title'],scope=scope,evidence=evidence[:7],links=links[:12],follow=follow)


def pdf_details(data,url,record):
    try:
        reader=PdfReader(io.BytesIO(data))
        if reader.is_encrypted:raise SourceError('PDF_UNREADABLE: provider PDF is encrypted.')
        matches=[]
        tokens=key(record['title']).split()
        for page_number,page in enumerate(reader.pages[:80],1):
            text=page.extract_text() or ''
            normalized=key(text)
            if key(record['title']) in normalized or (tokens and all(t in normalized.split() for t in tokens)):
                matches.append((page_number,text))
                if len(matches)>=2:break
        if not matches:
            return dict(title='Provider PDF',scope='document',evidence=[],links=[],follow=None,
                warning='No reliable course-title match was found in the PDF. Open the document to inspect it yourself.')
        evidence=[]
        for number,text in matches:
            lines=[line.strip() for line in text.splitlines() if line.strip()]
            # A page can list several programs. Preserve page scope and avoid promoting any values.
            at=next((i for i,line in enumerate(lines) if key(record['title']) in key(line)),0)
            excerpt=' '.join(lines[max(0,at-1):at+12])
            evidence.append(dict(label=f'Document context · page {number}',text=short(excerpt,150),scope='document_page',url=url+f'#page={number}'))
        return dict(title='Provider PDF',scope='document_page',evidence=evidence,links=[],follow=None,
            warning='PDF excerpts may include neighboring courses or old dates. Page context is not a verified course field.')
    except SourceError:raise
    except Exception:raise SourceError('PDF_UNREADABLE: text could not be extracted from the provider PDF.') from None


async def collect(record):
    url=record['source'].get('url')
    if not url:raise SourceError('NO_SOURCE_LINK: this sample does not include a public course link.')
    fetched_at=datetime.now(timezone.utc).isoformat()
    documents=[];warnings=[]
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12),follow_redirects=False,trust_env=False,
                                     headers={'User-Agent':'WorkforceNavigator/0.3 (public source details)','Accept':'text/html,application/pdf'}) as client:
            for _ in range(2):
                data,content_type,final_url=await download(client,url)
                if 'pdf' in content_type.lower() or data.startswith(b'%PDF'):
                    details=await asyncio.to_thread(pdf_details,data,final_url,record)
                elif 'html' in content_type.lower():
                    details=await asyncio.to_thread(html_details,data,final_url,record)
                else:raise SourceError('UNSUPPORTED_SOURCE: only public HTML and PDF pages can be read.')
                documents.append(dict(url=final_url,title=details['title'],scope=details['scope']))
                if details.get('warning'):warnings.append(details['warning'])
                for e in details['evidence']:e['retrieved_at']=fetched_at
                if len(documents)==1:
                    evidence=details['evidence'];links=details['links']
                else:
                    evidence+=details['evidence'];links+=details['links']
                url=details['follow']
                if not url or url in [d['url'] for d in documents]:break
    except (httpx.HTTPError,OSError):
        if not documents:raise SourceError('SOURCE_UNAVAILABLE: provider could not be reached. The sample remains available.') from None
        warnings.append('A linked document could not be retrieved; the collected page is still shown.')
    except SourceError as exc:
        if not documents:raise
        warnings.append(str(exc))
    return dict(retrieved_at=fetched_at,documents=documents,evidence=evidence,links=links,warnings=warnings,
                note='Source details are dated excerpts. Provider/pathway/document facts may cover several courses. They do not confirm individual eligibility, free access, or the search filters.')

import asyncio
import io
import socket
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from fastapi.testclient import TestClient
from navigator.app import app
from navigator import enrichment

RECORD={'title':'NextGen IT Support (AI-Powered)','source':{'url':'https://perscholas.org/locations/national-capital-region/'}}


def test_course_evidence_and_regional_schedule():
    html='''<html><title>IT support</title><nav>Unrelated $99 course</nav><main><h1>NextGen IT Support (AI-Powered)</h1>
    <p>Build computer troubleshooting skills through practical instruction and hands-on labs designed for beginning technology professionals.</p>
    <h3>Length</h3><p>15 weeks</p><h3>Requirements</h3><p>Complete 20 hours of prep work.</p>
    <h3>Upcoming classes 1 at Dallas</h3><table><tr><td>Wrong location</td></tr></table>
    <h3>Upcoming classes 1 at National Capital Region</h3><table><tr><th>Starts</th><th>Meets</th></tr><tr><td>February 16</td><td>Monday–Friday, remote</td></tr></table>
    <a href="/apply">Apply now</a><a href="http://127.0.0.1/">Apply secretly</a></main></html>'''
    details=enrichment.html_details(html,'https://www.perscholas.org/courses/nextgen/',RECORD)
    assert details['scope']=='course'
    assert any(x['label']=='Duration' and x['text']=='15 weeks' for x in details['evidence'])
    schedule=next(x for x in details['evidence'] if x['scope']=='course_location')
    assert 'February 16' in schedule['text'] and 'Wrong location' not in schedule['text']
    assert all('127.0.0.1' not in x['url'] for x in details['links'])


def test_provider_overview_follows_actual_course_and_udc_correct_flyer():
    details=enrichment.html_details('<main><h1>Our campus</h1><a href="/courses/nextgen/">NextGen IT Support (AI-Powered)</a></main>',
        RECORD['source']['url'],RECORD)
    assert details['scope']=='provider' and details['follow'].endswith('/courses/nextgen/')
    html='''<main><h1>Pathways</h1><h3>Construction</h3><p>Build skills</p><li>Carpentry</li><a href="https://docs.udc.edu/build.pdf">Program Flyer</a>
    <h3>Healthcare</h3><p>Train for healthcare careers.</p><h4>Direct Healthcare</h4><li>Nursing Assistant</li><a href="https://docs.udc.edu/health.pdf">Program Flyer</a>
    <h3>Technology</h3><li>IT</li><a href="https://docs.udc.edu/tech.pdf">Program Flyer</a></main>'''
    details=enrichment.html_details(html,'https://www.udc.edu/workforce-development/pathway',{'title':'Nursing Assistant'})
    assert details['scope']=='pathway' and details['follow']=='https://docs.udc.edu/health.pdf'
    assert any(x['label']=='Pathway' and x['text']=='Healthcare' for x in details['evidence'])


def test_pdf_course_context_and_unknown_course():
    writer=PdfWriter();page=writer.add_blank_page(500,500)
    font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
    page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):DictionaryObject({NameObject('/F1'):writer._add_object(font)})})
    stream=DecodedStreamObject();stream.set_data(b'BT /F1 12 Tf 20 450 Td (Nursing Assistant) Tj 0 -20 Td (120 hours; eligibility assessment required.) Tj ET')
    page[NameObject('/Contents')]=writer._add_object(stream)
    out=io.BytesIO();writer.write(out)
    result=enrichment.pdf_details(out.getvalue(),'https://docs.udc.edu/health.pdf',{'title':'Nursing Assistant'})
    assert result['scope']=='document_page'
    assert '120 hours' in result['evidence'][0]['text']
    assert '#page=1' in result['evidence'][0]['url']
    result=enrichment.pdf_details(out.getvalue(),'https://docs.udc.edu/health.pdf',{'title':'Unrelated course'})
    assert not result['evidence'] and result['warning']


def test_only_supported_public_https_sources(monkeypatch):
    assert not enrichment.allowed('https://www.udc.edu:bad/path')
    assert not enrichment.allowed('http://www.udc.edu/path')
    assert not enrichment.allowed('https://www.udc.edu.evil.test/')
    assert not enrichment.allowed('https://user:secret@www.udc.edu/')
    monkeypatch.setattr(socket,'getaddrinfo',lambda *a,**k:[(socket.AF_INET,socket.SOCK_STREAM,6,'',('127.0.0.1',443))])
    with pytest.raises(enrichment.SourceError):asyncio.run(enrichment.validate_url('https://www.udc.edu/path'))


def test_details_are_session_scoped_cached_and_exported(monkeypatch):
    from navigator import app as app_module
    calls=[]
    async def collect(record):
        calls.append(record['id'])
        return {'retrieved_at':'2026-12-16T20:00:00+00:00','documents':[],
                'evidence':[{'label':'Duration','text':'15 weeks','scope':'course','url':record['source']['url']}],
                'links':[],'warnings':[],'note':'Provider evidence; not an eligibility decision.'}
    monkeypatch.setattr(app_module,'collect',collect)
    with TestClient(app) as client:
        r=client.post('/api/search',json={'terms':['technology'],'collection':'curated'}).json()
        record=next(x for x in r['records'] if x['provider']=='Per Scholas')
        q={'search_id':r['search_id'],'record_id':record['id']}
        assert client.post('/api/details',json=q).status_code==200
        assert client.post('/api/details',json=q).status_code==200 and len(calls)==1
        comp=client.post('/api/compare',json={'search_id':r['search_id'],'ids':[record['id']]}).json()
        assert comp['records'][0]['source_details']['evidence'][0]['text']=='15 weeks'
        assert comp['records'][0]['price_usd'] is None
        export=client.post('/api/export',json={'search_id':r['search_id'],'scope':'filtered'})
        assert '15 weeks' in export.text
        assert client.post('/api/details',json={**q,'url':'https://example.com'}).status_code==422
        assert client.post('/api/details',json={**q,'record_id':'other'}).status_code==400
        client.cookies.clear()
        assert client.post('/api/details',json=q).status_code==400


def test_source_failure_leaves_sample_usable(monkeypatch):
    from navigator import app as app_module
    async def fail(record):raise enrichment.SourceError('ACCESS_DENIED: unavailable')
    monkeypatch.setattr(app_module,'collect',fail)
    with TestClient(app) as client:
        r=client.post('/api/search',json={'terms':['technology'],'collection':'curated'}).json()
        q={'search_id':r['search_id'],'record_id':r['records'][0]['id']}
        assert client.post('/api/details',json=q).status_code==400
        assert client.post('/api/compare',json={'search_id':r['search_id'],'ids':[q['record_id']]}).status_code==200


def test_fetch_rejects_unsafe_redirect_and_caps_download(monkeypatch):
    import httpx
    checked=[]
    async def validate(url):
        checked.append(url)
        if not enrichment.allowed(url):raise enrichment.SourceError('SOURCE_NOT_ALLOWED')
    monkeypatch.setattr(enrichment,'validate_url',validate)
    async def run():
        transport=httpx.MockTransport(lambda request:httpx.Response(302,headers={'location':'https://127.0.0.1/secret'}))
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(enrichment.SourceError):await enrichment.download(client,'https://www.udc.edu/path')
        assert checked[-1]=='https://127.0.0.1/secret'
        monkeypatch.setattr(enrichment,'MAX_BYTES',10)
        transport=httpx.MockTransport(lambda request:httpx.Response(200,content=b'x'*11,headers={'content-type':'text/html'}))
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(enrichment.SourceError,match='TOO_LARGE'):await enrichment.download(client,'https://www.udc.edu/path')
    asyncio.run(run())

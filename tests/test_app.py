import csv
import io
from fastapi.testclient import TestClient
from navigator.app import app


def test_end_to_end_local_parser_and_session_isolation():
    with TestClient(app) as client:
        q={'terms':['Pluralsight'],'filters':{'provider':'Pluralsight','max_cost_usd':0,'format':'online'}}
        p=client.post('/api/plan',json={'goal':'Can I get Pluralsight courses online for free?'})
        assert p.status_code==200, p.text
        plan=p.json()
        result=client.post('/api/search',json=q)
        assert result.status_code==200, result.text
        r=result.json()
        assert r['counts']['possible']==10
        planned=client.post('/api/search',json={'terms':plan['terms'],'filters':plan['filters']})
        assert planned.status_code==200, planned.text
        assert planned.json()['records']==r['records']
        r=planned.json()
        sid=r['search_id']; ids=[x['id'] for x in r['records']]
        comp=client.post('/api/compare',json={'search_id':sid,'ids':ids[:4]})
        assert comp.status_code==200, comp.text
        assert client.post('/api/compare',json={'search_id':sid,'ids':ids[:5]}).status_code==422
        export=client.post('/api/export',json={'search_id':sid,'scope':'raw'})
        assert export.status_code==200
        rows=list(csv.DictReader(io.StringIO(export.content.decode('utf-8-sig'))))
        assert len(rows)==10 and rows[0]['provider']=='Pluralsight'
        assert rows[0]['source'] and rows[0]['retrieved_at']
        selected=client.post('/api/export',json={'search_id':sid,'scope':'selected','ids':ids[:2]})
        assert len(list(csv.DictReader(io.StringIO(selected.content.decode('utf-8-sig')))))==2
        cookie=client.cookies.get('navigator_session')
        client.cookies.clear()
        assert client.post('/api/compare',json={'search_id':sid,'ids':ids[:1]}).status_code==400
        client.cookies.set('navigator_session',cookie)
        assert client.post('/api/reset').status_code==200
        assert client.post('/api/compare',json={'search_id':sid,'ids':ids[:1]}).status_code==400


def test_http_validation_and_pagination():
    with TestClient(app) as client:
        assert client.post('/api/search',json={'terms':['A'],'url':'https://bad.test'}).status_code==422
        r=client.post('/api/search',json={'terms':['A'],'page_budget':1}).json()
        assert r['counts']['raw_rows']==100
        q={'search_id':r['search_id'],'cursor':r['cursor']}
        assert client.post('/api/next',json=q).json()['counts']['raw_rows']==200
        assert client.post('/api/next',json=q).status_code==400
        assert client.post('/api/search',json={'terms':['A']},headers={'Origin':'http://other.test'}).status_code==403
        failed=client.post('/api/search',json={'terms':['A'],'mode':'live'}).json()
        assert failed['coverage']=='unavailable' and failed['counts'] is None
        assert client.post('/api/search',json={'terms':['Pluralsight']}).json()['counts']['raw_rows']==10


def test_local_planning_and_starters_without_subprocesses(monkeypatch):
    import subprocess
    def forbidden(*args,**kwargs): raise AssertionError('Search launched an unexpected subprocess')
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    with TestClient(app) as client:
        config=client.get('/api/config').json()
        assert config['planner']=='spacy' and config['local_planning']
        for goal in ['I want to get into IT','I’m interested in healthcare','Can I get Pluralsight courses online for free?']:
            response=client.post('/api/plan',json={'goal':goal})
            assert response.status_code==200, response.text
            parsed=response.json()
            result=client.post('/api/search',json={k:parsed[k] for k in ('terms','filters','collection')})
            assert result.status_code==200 and result.json()['counts']['unique_matches']>0
        assert client.post('/api/plan',json={'goal':'I need a new career'}).status_code==400

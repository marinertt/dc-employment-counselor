import csv
import io
import time
import pytest
from pydantic import ValidationError
from navigator.core import Engine, SearchRequest, CompareRequest, load_listing, ROOT, TTL


def all_results(engine):
    r=engine.search({'terms':['A']})
    while r['cursor']:
        r=engine.next({'search_id':r['search_id'],'cursor':r['cursor']})
    return r


def test_fixture_totals_and_expected_unique():
    e=Engine(); r=all_results(e)
    assert (r['counts']['raw_rows'],r['counts']['unique_matches'],r['counts']['repeat_rows'])==(1000,963,37)
    with (ROOT/'samples/DCNetworks_A_unique.csv').open(encoding='utf-8-sig',newline='') as f:
        expected=[row[:6] for row in list(csv.reader(f))[1:]]
    assert {tuple(x['raw_fields']) for x in r['records']}=={tuple(x) for x in expected}
    assert r['coverage']=='complete_for_sample_query'


def test_pluralsight_is_not_free_or_confirmed_online():
    e=Engine(); r=e.search({'terms':['Pluralsight'],'filters':{'provider':'Pluralsight','max_cost_usd':0,'format':'online'}})
    assert r['counts']['raw_rows']==10
    assert r['counts']['confirmed']==0
    assert r['counts']['possible']==10
    with (ROOT/'samples/DCNetworks_A_Pluralsight.csv').open(encoding='utf-8-sig',newline='') as f:
        expected=[row[:6] for row in list(csv.reader(f))[1:]]
    assert {tuple(x['raw_fields']) for x in r['records']}=={tuple(x) for x in expected}
    for x in r['records']:
        assert x['address']=='Online' and x['format_raw']=='Not applicable'
        assert x['price_usd'] is None and x['format'] is None


def test_cursor_single_use_cross_session_and_expiry():
    e=Engine(); r=e.search({'terms':['A'],'page_budget':1})
    q={'search_id':r['search_id'],'cursor':r['cursor']}
    e.next(q)
    with pytest.raises(ValueError): e.next(q)
    with pytest.raises(ValueError): Engine().next(q)
    e.searches[r['search_id']]['touched']=time.monotonic()-TTL-1
    with pytest.raises(ValueError): e.result(r['search_id'])


@pytest.mark.parametrize('values',[{'terms':[]},{'terms':['a']*4},{'terms':['https://example.com']},
    {'terms':['a'],'url':'https://example.com'},{'terms':['a'],'filters':{'max_cost_usd':-1}},
    {'terms':['a'],'filters':{'max_weeks':-1}},{'terms':['a'],'filters':{'arbitrary':1}},
    {'terms':['a'],'page_budget':4},{'terms':['a'],'mode':'other'}])
def test_invalid_search(values):
    with pytest.raises(ValidationError): SearchRequest.model_validate(values)


def test_compare_only_returned_ids_and_four_max():
    e=Engine(); r=e.search({'terms':['Pluralsight']}); ids=[x['id'] for x in r['records']]
    assert len(e.compare({'search_id':r['search_id'],'ids':ids[:4]})['records'])==4
    with pytest.raises(ValueError): e.compare({'search_id':r['search_id'],'ids':ids[:5]})
    with pytest.raises(ValueError): e.compare({'search_id':r['search_id'],'ids':['bogus']})
    with pytest.raises(ValueError): Engine().compare({'search_id':r['search_id'],'ids':ids[:1]})


def test_csv_multiline_and_formula_roundtrip():
    e=Engine(); r=all_results(e)
    exported=list(csv.DictReader(io.StringIO(e.export(r['search_id'],'raw'))))
    assert len(exported)==1000
    assert exported[0]['provider_raw']==load_listing()[0]['provider_raw']
    assert '\n' in exported[0]['provider_raw']
    first=next(iter(e.searches[r['search_id']]['fetched'].values()))
    first['title']=' =HYPERLINK("bad")'
    rows=list(csv.DictReader(io.StringIO(e.export(r['search_id'],'raw'))))
    assert rows[0]['title'].startswith("'")


def test_curated_separate_live_failure_and_sample_recovery():
    e=Engine(); result=e.search({'mode':'live','terms':['A']})
    assert result['counts'] is None and result['coverage']=='unavailable'
    curated=e.search({'terms':['a'],'collection':'curated'})
    assert curated['counts']['source_rows']==83
    assert all(x['source']['collection']=='curated' for x in curated['records'])
    assert all(x['price_usd'] is None for x in curated['records'])
    assert all_results(e)['counts']['raw_rows']==1000


def test_round_robin_and_exclusions():
    e=Engine(); r=e.search({'terms':['A','Pluralsight'],'page_budget':2,'filters':{'exclusions':['Pluralsight']}})
    assert r['counts']['pages_read']==2
    assert r['counts']['raw_rows']>=100
    assert any(x['provider']=='Pluralsight' for x in r['excluded'])
    assert not any(x['provider']=='Pluralsight' for x in r['records'])

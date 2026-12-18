import asyncio
import pytest
from navigator.planner import get_planner, plan


def parse(goal):
    return get_planner().parse(goal)


def test_pluralsight_free_online():
    result=asyncio.run(plan('Can I get Pluralsight courses online for free?'))
    assert result['planner']=='spacy'
    assert result['terms']==['Pluralsight']
    assert result['filters']['provider']=='Pluralsight'
    assert result['filters']['max_cost_usd']==0
    assert result['filters']['format']=='online'
    assert result['collection']=='listing'


def test_topics_and_fallback_words():
    assert parse('I want to get into IT, but I am not sure where to start')['terms']==['technology','computer','cyber']
    assert parse('I’m interested in healthcare')['terms']==['health','medical','nursing']
    assert parse('I want to learn welding')['terms']==['welding']
    assert parse('Can it help me learn accounting?')['terms']==['accounting','bookkeeping']
    assert 'technology' not in parse('Can it help me learn accounting?')['terms']


def test_limits_locations_and_exclusions():
    result=parse('I want nursing online under $500 within 12 weeks, but not medical billing')
    assert result['filters']['format']=='online'
    assert result['filters']['max_cost_usd']==500
    assert result['filters']['max_weeks']==12
    assert result['filters']['exclusions']==['medical billing']
    result=parse('IT without cybersecurity')
    assert 'cybersecurity' in result['filters']['exclusions']
    assert parse("Healthcare, but I don't want nursing")['filters']['exclusions']==['nursing','nurse','CNA']
    assert parse('Healthcare in Washington, DC')['filters']['location']=='DC'
    assert parse('Carpentry in person up to six weeks')['filters']['max_weeks']==6
    assert parse('Accounting no more than 3 months')['filters']['max_weeks']==13
    assert parse('Accounting at most 1,000 dollars')['filters']['max_cost_usd']==1000


@pytest.mark.parametrize('goal',[
    'I need a new career', '', 'https://example.com', 'IT under $-5',
    'IT over $500', 'IT not online', 'IT online or classroom', 'IT within -4 weeks',
])
def test_unsupported_or_ambiguous_requests_clarify(goal):
    with pytest.raises(ValueError): parse(goal)


def test_provider_and_no_remote_services(monkeypatch):
    import socket
    import subprocess
    def forbidden(*args,**kwargs): raise AssertionError('Unexpected remote connection or child process')
    monkeypatch.setattr(socket.socket,'connect',forbidden)
    monkeypatch.setattr(subprocess,'Popen',forbidden)
    assert parse('Free remote training from Per Scholas')['filters']['provider']=='Per Scholas'
    assert parse('Free remote training from Per Scholas')['filters']['max_cost_usd']==0

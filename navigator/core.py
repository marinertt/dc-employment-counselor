"""Offline source, evidence-aware matching, and expiring search state."""
import csv
import io
import json
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

ROOT = Path(__file__).resolve().parent.parent
TTL = 1800
class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)

class Filters(Strict):
    provider: str | None = Field(default=None, max_length=120)
    location: str | None = Field(default=None, max_length=120)
    format: Literal['online', 'classroom', 'hybrid'] | None = None
    max_weeks: float | None = Field(default=None, ge=0)
    max_cost_usd: float | None = Field(default=None, ge=0)
    funding: Literal['confirmed', 'unknown'] | None = None
    exclusions: list[str] = Field(default_factory=list, max_length=10)

class SearchRequest(Strict):
    mode: Literal['sample', 'live'] = 'sample'
    terms: list[str] = Field(min_length=1, max_length=3)
    filters: Filters = Field(default_factory=Filters)
    page_budget: int = Field(default=3, ge=1, le=3, strict=True)
    collection: Literal['listing', 'curated'] = 'listing'

    @field_validator('terms')
    @classmethod
    def valid_terms(cls, terms):
        if any(not 1 <= len(t.strip()) <= 80 or re.search(r'https?://|www\.', t, re.I) for t in terms):
            raise ValueError('Use 1–3 search terms of 1–80 characters, without URLs.')
        return list(dict.fromkeys(t.strip() for t in terms))

class NextRequest(Strict):
    search_id: str
    cursor: str

class CompareRequest(Strict):
    search_id: str
    ids: list[str] = Field(min_length=1, max_length=4)

class Plan(Strict):
    terms: list[str] = Field(min_length=1, max_length=3)
    filters: Filters = Field(default_factory=Filters)
    explanations: list[str] = Field(default_factory=list)


def norm(value):
    return ' '.join(str(value).casefold().split())


def load_listing():
    records = []
    with (ROOT / 'samples/DCNetworks_A_001-010.csv').open(encoding='utf-8-sig', newline='') as file:
        for row in csv.reader(file):
            if not records and row[0] == 'Program Name':
                continue
            title, outcome, provider, address, duration, fmt, page, index, flag = row
            records.append(dict(id=f'sample-A-{int(page):03}-{int(index):03}', title=title,
                provider=provider.splitlines()[0], provider_raw=provider, leads_to=outcome,
                address=address, duration_raw=duration, weeks=None, format_raw=fmt,
                format={'online': 'online', 'classroom': 'classroom', 'hybrid': 'hybrid'}.get(norm(fmt)),
                price_usd=None, cost_raw='Not published in fixture', wioa_approval='unknown', funding='unknown',
                next_start='unknown', entry='unknown', repeat_raw=flag,
                source=dict(mode='sample', collection='listing', category='A', page=int(page), row=int(index),
                            host='www.dcnetworks.org', url=None),
                raw_fields=row[:6]))
    return records


def load_curated():
    records = []
    for i, r in enumerate(json.loads((ROOT / 'samples/catalog.json').read_text())):
        records.append(dict(id=f'curated-{i+1:03}', title=r['course'], provider=r['provider'],
            provider_raw=r['provider'], leads_to=r.get('field', 'unknown'), address='unknown',
            duration_raw=r.get('duration', 'unknown'), weeks=None, format_raw=r.get('format', 'unknown'),
            format={'remote': 'online', 'online': 'online', 'classroom': 'classroom', 'hybrid': 'hybrid'}.get(norm(r.get('format', ''))),
            price_usd=None, cost_raw=r.get('cost', 'unknown'), wioa_approval=r.get('approval', 'unknown'),
            funding='unknown', next_start=r.get('start', 'unknown'), entry=r.get('entry', 'unknown'),
            source=dict(mode='sample', collection='curated', label=r.get('source'), url=r.get('url')),
            raw_fields=[r.get(k, '') for k in ('course', 'field', 'provider', 'url', 'duration', 'format')]))
    return records


def match_fields(record, term):
    return [k for k in ('title', 'provider', 'leads_to') if norm(term) in norm(record[k]) or
            all(t in norm(record[k]).split() for t in norm(term).split())]


def assess(record, filters):
    unknown, rejected = [], []
    for key, field in [('provider', 'provider'), ('location', 'address'), ('format', 'format'),
                       ('max_weeks', 'weeks'), ('max_cost_usd', 'price_usd'), ('funding', 'funding')]:
        wanted = getattr(filters, key)
        if wanted is None:
            continue
        value = record.get(field)
        if key == 'funding' and wanted == 'unknown' and value == 'unknown':
            continue
        if value is None or value == 'unknown':
            unknown.append(field)
        elif key.startswith('max_'):
            if value > wanted:
                rejected.append(field)
        elif norm(wanted) not in norm(value):
            rejected.append(field)
    for phrase in filters.exclusions:
        if norm(phrase) and norm(phrase) in norm(' '.join(str(record.get(k, '')) for k in ('title', 'provider', 'leads_to'))):
            rejected.append('exclusion: ' + phrase)
    return unknown, rejected


class Engine:
    """One engine per browser session; cursors never cross session boundaries."""
    def __init__(self):
        self.searches = {}

    def clean(self):
        now = time.monotonic()
        self.searches = {k: v for k, v in self.searches.items() if now-v['touched'] < TTL}

    def get(self, search_id):
        self.clean()
        if search_id not in self.searches:
            raise ValueError('SEARCH_EXPIRED: unknown search or session; run a new search.')
        self.searches[search_id]['touched'] = time.monotonic()
        return self.searches[search_id]

    def search(self, request):
        q = SearchRequest.model_validate(request)
        self.clean()
        if q.mode == 'live':
            return dict(search_id=None, records=[], counts=None, coverage='unavailable', cursor=None,
                warnings=[dict(code='LIVE_NOT_VERIFIED', message='Live Program Search is disabled until keyword, provider, empty-result, pagination, timeout and cancellation integration checks pass. Choose Sample explicitly.')])
        if len(self.searches) >= 10:
            oldest = min(self.searches, key=lambda sid: self.searches[sid]['touched'])
            del self.searches[oldest]
        data = load_listing() if q.collection == 'listing' else load_curated()
        queues = [[r for r in data if match_fields(r, term)] for term in q.terms]
        sid = secrets.token_urlsafe(24)
        self.searches[sid] = dict(q=q, queues=queues, offsets=[0]*len(queues), turn=0,
            fetched={}, pages=0, cursor=None, touched=time.monotonic(),
            retrieved_at=datetime.now(timezone.utc).isoformat(), source_rows=len(data))
        return self.advance(sid, q.page_budget)

    def next(self, request):
        q = NextRequest.model_validate(request)
        state = self.get(q.search_id)
        if not state['cursor'] or not secrets.compare_digest(state['cursor'], q.cursor):
            raise ValueError('INVALID_CURSOR: cursor does not belong to this search or has already been used.')
        state['cursor'] = None
        return self.advance(q.search_id, state['q'].page_budget)

    def advance(self, sid, budget):
        s = self.get(sid)
        for _ in range(budget):
            n = len(s['queues'])
            chosen = next(((s['turn']+i) % n for i in range(n)
                           if s['offsets'][(s['turn']+i) % n] < len(s['queues'][(s['turn']+i) % n])), None)
            if chosen is None:
                break
            offset = s['offsets'][chosen]
            for record in s['queues'][chosen][offset:offset+100]:
                s['fetched'][record['id']] = record
            s['offsets'][chosen] += 100
            s['turn'] = (chosen+1) % n
            s['pages'] += 1
        more = any(o < len(rows) for o, rows in zip(s['offsets'], s['queues']))
        s['cursor'] = secrets.token_urlsafe(24) if more else None
        return self.result(sid)

    def result(self, sid):
        s = self.get(sid)
        groups = {}
        for r in s['fetched'].values():
            key = tuple(r['raw_fields'])
            groups.setdefault(key, []).append(r)
        confirmed, possible, excluded = [], [], []
        for occurrences in groups.values():
            r = dict(occurrences[0])
            enriched = next((x.get('source_details') for x in occurrences if x.get('source_details')), None)
            if enriched: r['source_details'] = enriched
            r['occurrences'] = [x['source'] for x in occurrences]
            r['occurrence_ids'] = [x['id'] for x in occurrences]
            r['match_evidence'] = {term: match_fields(r, term) for term in s['q'].terms if match_fields(r, term)}
            unknown, rejected = assess(r, s['q'].filters)
            r['unresolved'] = unknown
            r['exclusion_reasons'] = rejected
            r['status'] = 'excluded' if rejected else 'possible' if unknown else 'confirmed'
            (excluded if rejected else possible if unknown else confirmed).append(r)
        def rank(r):
            exact = any(norm(t) in (norm(r['title']), norm(r['provider'])) for t in s['q'].terms)
            phrase = any(norm(t) in norm(r['title']) or norm(t) in norm(r['provider']) for t in s['q'].terms)
            return (not exact, not phrase, norm(r['title']), norm(r['provider']), r['id'])
        for group in (confirmed, possible, excluded):
            group.sort(key=rank)
        records = confirmed + possible
        similar = {}
        for r in records:
            similar.setdefault(norm(r['title']), []).append(r['id'])
        for r in records:
            r['similar_ids'] = [i for i in similar[norm(r['title'])] if i != r['id']]
        raw = len(s['fetched'])
        return dict(search_id=sid, records=records, excluded=excluded, raw_records=list(s['fetched'].values()),
            counts=dict(pages_read=s['pages'], raw_rows=raw, repeat_rows=raw-len(groups), unique_matches=len(groups),
                        confirmed=len(confirmed), possible=len(possible), exclusions=len(excluded),
                        unresolved_values=sum(len(r['unresolved']) for r in records),
                        unknown_costs=sum(r['price_usd'] is None for r in records), source_rows=s['source_rows']),
            coverage='partial' if s['cursor'] else 'complete_for_sample_query', cursor=s['cursor'],
            retrieved_at=s['retrieved_at'], terms=s['q'].terms, filters=s['q'].filters.model_dump(exclude_none=True),
            locally_applied_filters=list(s['q'].filters.model_dump(exclude_none=True, exclude_defaults=True)),
            warnings=[dict(code='SAMPLE_COVERAGE', message='Offline snapshot. The A listing is alphabetically biased; it is not the full catalog. Curated records are a separate historical collection. Prices, approval, funding, access and availability require independent confirmation.')])

    def compare(self, request):
        q = CompareRequest.model_validate(request)
        if len(set(q.ids)) != len(q.ids):
            raise ValueError('Comparison IDs must be distinct.')
        result = self.result(q.search_id)
        allowed = {r['id']: r for r in result['records']}
        if any(i not in allowed for i in q.ids):
            raise ValueError('INVALID_RECORD: select only records returned by this search.')
        return dict(records=[allowed[i] for i in q.ids], fields=['provider', 'leads_to', 'address', 'format_raw',
            'duration_raw', 'cost_raw', 'wioa_approval', 'funding', 'next_start', 'entry', 'source_details'],
            guidance='Listing, platform access, published price, funding and individual eligibility are separate facts. Verify each with the provider.')

    def export(self, search_id, scope, ids=None):
        s = self.get(search_id)
        if scope == 'raw':
            rows = list(s['fetched'].values())
        else:
            rows = self.result(search_id)['records']
            if ids:
                allowed = {r['id'] for r in rows}
                if not set(ids) <= allowed:
                    raise ValueError('INVALID_RECORD')
                rows = [r for r in rows if r['id'] in ids]
        out = io.StringIO(newline='')
        fields = ['id', 'title', 'leads_to', 'provider', 'provider_raw', 'address', 'duration_raw', 'format_raw',
                  'price_usd', 'cost_raw', 'wioa_approval', 'funding', 'next_start', 'source', 'occurrences', 'retrieved_at']
        writer = csv.DictWriter(out, fields)
        writer.writeheader()
        for record in rows:
            r = dict(record, retrieved_at=s['retrieved_at'])
            safe = {}
            for k in fields:
                v = r.get(k, '')
                if isinstance(v, (dict, list)):
                    v = json.dumps(v, ensure_ascii=False)
                v = '' if v is None else str(v)
                safe[k] = "'"+v if v.lstrip().startswith(('=', '+', '-', '@')) else v
            writer.writerow(safe)
        return out.getvalue()

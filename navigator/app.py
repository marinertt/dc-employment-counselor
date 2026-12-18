import asyncio
import csv
import io
import json
import secrets
import time
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field
from .core import ROOT, TTL, Strict, SearchRequest, NextRequest, CompareRequest, Engine
from .planner import plan, get_planner
from .enrichment import collect, SourceError

sessions = {}

async def expire():
    while True:
        await asyncio.sleep(30)
        stale = [sid for sid, s in list(sessions.items()) if time.monotonic()-s['touched'] > TTL and not s['lock'].locked()]
        for sid in stale:
            sessions.pop(sid, None)

@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(get_planner)
    app.state.source_semaphore = asyncio.Semaphore(1)
    task = asyncio.create_task(expire())
    yield
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    sessions.clear()

app = FastAPI(title='SPARKTACUS Workforce Navigator', lifespan=lifespan)

@app.middleware('http')
async def boundaries(request: Request, call_next):
    # Local pilot: no cross-site requests, no remote public hosting by accident.
    host = request.headers.get('host', '').split(':')[0]
    if host not in ('127.0.0.1', 'localhost', 'testserver'):
        return Response('Unsupported host', status_code=400)
    if request.method != 'GET' and request.headers.get('origin'):
        from urllib.parse import urlparse
        if urlparse(request.headers['origin']).netloc != request.headers.get('host'):
            return Response('Cross-origin request rejected', status_code=403)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Content-Security-Policy'] = "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'"
    return response

async def state(request, response):
    token = request.cookies.get('navigator_session')
    s = sessions.get(token)
    if s and time.monotonic()-s['touched'] > TTL:
        sessions.pop(token)
        s = None
    if not s:
        if len(sessions) >= 12:
            raise HTTPException(503, 'Pilot session capacity reached. Try again later.')
        token = secrets.token_urlsafe(32)
        s = dict(engine=Engine(), touched=time.monotonic(), results={}, lock=asyncio.Lock())
        sessions[token] = s
        response.set_cookie('navigator_session', token, httponly=True, samesite='strict', max_age=TTL)
    s['touched'] = time.monotonic()
    # Refresh cookie on activity so it has the same inactivity TTL as memory.
    response.set_cookie('navigator_session', token, httponly=True, samesite='strict', max_age=TTL)
    return s

async def run_search_operation(s, name, args):
    started = time.monotonic()
    try:
        async with s['lock']:
            operation = {'search': s['engine'].search, 'next': s['engine'].next, 'compare': s['engine'].compare}[name]
            result = await asyncio.to_thread(operation, args)
        # Counts and latency only; never log input or identifiers.
        print(json.dumps(dict(event='search_operation', operation=name, latency_ms=round((time.monotonic()-started)*1000),
                              mode=args.get('mode'), counts=result.get('counts'))), flush=True)
        return result
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from None
    except TimeoutError:
        raise HTTPException(504, 'TIMEOUT: source call did not complete; reset the session and retry.') from None

@app.get('/api/config')
async def config():
    return dict(live_enabled=False, planner='spacy', parser_version='1.0', local_planning=True, ttl_minutes=30)

class PlanningRequest(Strict):
    goal: str = Field(min_length=1, max_length=4000)
    mode: Literal['sample', 'live'] = 'sample'

@app.post('/api/plan')
async def planning(q: PlanningRequest, request: Request, response: Response):
    s = await state(request, response)
    try:
        return await plan(q.goal, q.mode)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    except Exception:
        raise HTTPException(503, 'PLANNING_UNAVAILABLE: use manual filters or retry.') from None

@app.post('/api/search')
async def search(q: SearchRequest, request: Request, response: Response):
    s = await state(request, response)
    result = await run_search_operation(s, 'search', q.model_dump())
    if result.get('search_id'):
        # Bound per-session memory. New search replaces previous search and selection scope.
        s['results'] = {result['search_id']: result}
    return result

@app.post('/api/next')
async def next_results(q: NextRequest, request: Request, response: Response):
    s = await state(request, response)
    if q.search_id not in s['results']:
        raise HTTPException(400, 'SEARCH_EXPIRED: run a new search.')
    result = await run_search_operation(s, 'next', q.model_dump())
    s['results'][q.search_id] = result
    return result

@app.post('/api/compare')
async def compare(q: CompareRequest, request: Request, response: Response):
    s = await state(request, response)
    if q.search_id not in s['results']:
        raise HTTPException(400, 'SEARCH_EXPIRED: run a new search.')
    return await run_search_operation(s, 'compare', q.model_dump())

class DetailsRequest(Strict):
    search_id: str
    record_id: str

@app.post('/api/details')
async def source_details(q: DetailsRequest, request: Request, response: Response):
    s = await state(request, response)
    if q.search_id not in s['results']:
        raise HTTPException(400, 'SEARCH_EXPIRED: run a new search.')
    async with s['lock']:
        try:
            record = s['engine'].compare({'search_id': q.search_id, 'ids': [q.record_id]})['records'][0]
            if record.get('source_details'):
                return record['source_details']
            async def bounded_collect():
                async with request.app.state.source_semaphore:
                    return await collect(record)
            details = await asyncio.wait_for(bounded_collect(), timeout=40)
            source = s['engine'].get(q.search_id)
            for raw in source['fetched'].values():
                if raw['raw_fields'] == record['raw_fields']:
                    raw['source_details'] = details
            s['results'][q.search_id] = s['engine'].result(q.search_id)
            return details
        except (SourceError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from None
        except TimeoutError:
            raise HTTPException(504, 'SOURCE_TIMEOUT: source details took too long. Your sample results are still available.') from None

class ExportRequest(Strict):
    search_id: str
    scope: Literal['raw', 'filtered', 'selected']
    ids: list[str] = Field(default_factory=list, max_length=4)

@app.post('/api/export')
async def export(q: ExportRequest, request: Request, response: Response):
    s = await state(request, response)
    result = s['results'].get(q.search_id)
    if not result:
        raise HTTPException(400, 'SEARCH_EXPIRED: run a new search.')
    rows = result['raw_records'] if q.scope == 'raw' else result['records']
    if q.scope == 'selected':
        if not q.ids or not set(q.ids) <= {r['id'] for r in rows}:
            raise HTTPException(400, 'INVALID_RECORD: select returned courses first.')
        rows = [r for r in rows if r['id'] in q.ids]
    output = io.StringIO(newline='')
    fields = ['id','title','provider','provider_raw','leads_to','address','format_raw','duration_raw','price_usd',
              'cost_raw','wioa_approval','funding','next_start','entry','source','source_details','occurrences','retrieved_at','query_terms','applied_filters','coverage']
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()
    for record in rows:
        row = dict(record, retrieved_at=result['retrieved_at'], query_terms=result['terms'], applied_filters=result['filters'], coverage=result['coverage'])
        safe = {}
        for key in fields:
            value = row.get(key)
            value = json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else '' if value is None else str(value)
            safe[key] = "'"+value if value.lstrip().startswith(('=', '+', '-', '@')) else value
        writer.writerow(safe)
    download = Response(('\ufeff'+output.getvalue()).encode(), media_type='text/csv; charset=utf-8',
                        headers={'Content-Disposition': f'attachment; filename="training-{q.scope}.csv"'})
    for key, value in response.raw_headers:
        if key == b'set-cookie':
            download.raw_headers.append((key, value))
    return download

@app.post('/api/reset')
async def reset(request: Request, response: Response):
    s = sessions.pop(request.cookies.get('navigator_session'), None)
    response.delete_cookie('navigator_session')
    return {'reset':True}

@app.get('/')
async def index():
    return FileResponse(ROOT / 'navigator/static/index.html')

app.mount('/static', StaticFiles(directory=ROOT / 'navigator/static'), name='static')

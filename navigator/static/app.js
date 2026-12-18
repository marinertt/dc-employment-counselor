'use strict';
const $ = id => document.getElementById(id);
const state = {result:null, selected:new Set(), page:0, group:'confirmed', busy:false};
const size=12;
function el(tag, text, cls) { const node=document.createElement(tag); if(text!==undefined)node.textContent=text; if(cls)node.className=cls; return node; }
function error(message) { if(message)$('results').hidden=false; $('error').textContent=message; $('error').hidden=!message; }
async function api(path, body, download=false) {
 const response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
 if(!response.ok){let data;try{data=await response.json();}catch{throw Error('Request failed. Try again.');}throw Error(typeof data.detail==='string'?data.detail:'Check the search terms and filter values.');}
 return download ? response.blob() : response.json();
}
function busy(value){state.busy=value;for(const id of ['search-button','plan-button','run-plan','more','compare','reset','example'])$(id).disabled=value;$('results').setAttribute('aria-busy',String(value));}
function termValues(){return [...$('terms').querySelectorAll('input')].map(i=>i.value.trim()).filter(Boolean);}
function addTerm(value=''){if($('terms').children.length>=3)return;const wrap=el('div',undefined,'term'), input=el('input');input.value=value;input.maxLength=80;input.required=true;input.setAttribute('aria-label','Search term');const remove=el('button','×');remove.type='button';remove.setAttribute('aria-label','Remove search term');remove.onclick=()=>{if($('terms').children.length>1)wrap.remove();};wrap.append(input,remove);$('terms').append(wrap);}
function filters(){const f={};for(const key of ['provider','location','format','funding'])if($(key).value.trim())f[key]=$(key).value.trim();if($('weeks').value!=='')f.max_weeks=Number($('weeks').value);if($('cost').value!=='')f.max_cost_usd=Number($('cost').value);if($('free').checked)f.max_cost_usd=0;const excluded=$('exclusions').value.split(',').map(x=>x.trim()).filter(Boolean);if(excluded.length)f.exclusions=excluded;return f;}
function applyPlan(plan){if(plan.collection)$('collection').value=plan.collection;$('terms').replaceChildren();plan.terms.forEach(addTerm);const f=plan.filters;for(const key of ['provider','location','format','funding'])$(key).value=f[key]||'';$('weeks').value=f.max_weeks??'';$('cost').value=f.max_cost_usd??'';$('free').checked=f.max_cost_usd===0;$('exclusions').value=(f.exclusions||[]).join(', ');$('plan-note').textContent=plan.explanations.join(' ');$('plan-note').hidden=false;$('plan-actions').hidden=false;$('run-plan').focus();}
async function planGoal(event, runImmediately=false){
 event?.preventDefault();if(state.busy)return;busy(true);error('');
 try{
  const goal=$('goal').value.trim();
  if(!goal)throw Error('Tell me a skill, a job, or something you’d like to learn.');
  const plan=await api('plan',{goal,mode:$('mode').value});
  applyPlan(plan);
  if(runImmediately){busy(false);await search();}
 }catch(e){$('results').hidden=false;error(e.message);}
 finally{busy(false);if(!runImmediately&&!$('plan-actions').hidden)$('run-plan').focus();}
}

async function search(event){event?.preventDefault();if(state.busy)return;busy(true);error('');$('results').hidden=false;$('announcement').textContent='Looking for programs…';try{const result=await api('search',{mode:$('mode').value,collection:$('collection').value,terms:termValues(),filters:filters(),page_budget:Number($('budget').value)});state.result=result;state.selected.clear();state.page=0;state.group=result.counts?.confirmed?'confirmed':'possible';render();$('refinements').open=false;$('results').focus();}catch(e){error(e.message);$('announcement').textContent='Search failed. Any displayed results are from your previous successful search.';}finally{busy(false);}}
function badge(text, possible=false){return el('span',text,'badge'+(possible?' possible':''));}
function fact(label,value){const box=el('div',undefined,'fact');box.append(el('small',label),el('span',value??'Unknown'));return box;}
function sourceText(r){const s=r.source;return s.collection==='listing'?`DC Networks · A · page ${s.page}, row ${s.row}`:`Curated prototype · ${s.label||'source not supplied'}`;}
function card(r){const item=el('article',undefined,'card'+(state.selected.has(r.id)?' selected':''));const top=el('div',undefined,'card-top');top.append(badge(r.status==='possible'?'Missing details':'Matches your search',r.status==='possible'));const label=el('label',undefined,'select-label'),check=el('input');check.type='checkbox';check.checked=state.selected.has(r.id);check.setAttribute('aria-label','Compare '+r.title);check.onchange=()=>{if(check.checked&&state.selected.size===4){check.checked=false;error('Compare up to four programs. Remove one to add another.');return;}check.checked?state.selected.add(r.id):state.selected.delete(r.id);item.classList.toggle('selected',check.checked);tray();};label.append(check,el('span','Compare'));top.append(label);item.append(top,el('p',r.provider,'provider'),el('h3',r.title));const facts=el('div',undefined,'facts');facts.append(fact('Published price',r.price_usd===null?'Cost to verify':`$${r.price_usd}`),fact('Format',r.format||r.format_raw),fact('Duration',r.duration_raw),fact('Funding',r.funding));item.append(facts);item.append(el('p',Object.entries(r.match_evidence).map(([term,fields])=>`“${term}” matches ${fields.join(', ')}`).join(' · '),'match-reason'));const details=el('details');details.append(el('summary','Evidence & next steps'));for(const [name,value]of [['Source',sourceText(r)],['Provider (original)',r.provider_raw],['Location',r.address],['Outcome',r.leads_to],['Format (original)',r.format_raw],['Cost (original)',r.cost_raw],['Program approval',r.wioa_approval],['Next start',r.next_start],['Entry requirements',r.entry]])details.append(el('p',`${name}: ${value}`));if(r.unresolved.length)details.append(el('p','Still need to check: '+r.unresolved.map(fieldName).join(', ')));details.append(el('p',`Occurrences fetched: ${r.occurrences.length}. Verify access, current availability, total fees and eligibility directly with the provider.`));if(r.similar_ids?.length)details.append(el('p','Similar title found in another offering; review separately.'));if(r.source.url){try{const url=new URL(r.source.url);if(url.protocol==='https:'||url.protocol==='http:'){const a=el('a','Visit source ↗');a.href=url.href;a.target='_blank';a.rel='noopener';details.append(a);}}catch{}}item.append(details);if(r.source.url){const button=el('button',r.source_details?'Refresh display of source details':'Get source details','secondary source-details-button');const panel=el('section',undefined,'source-details');panel.setAttribute('aria-live','polite');if(r.source_details){showSourceDetails(panel,r.source_details);button.hidden=true;}button.onclick=()=>loadSourceDetails(r,button,panel);item.append(button,panel);}return item;}
function tray(){$('compare-tray').hidden=state.selected.size===0;$('selection-count').textContent=state.selected.size+' selected';}
function render(){const r=state.result;if(!r)return;if(!r.counts){error(r.warnings.map(w=>w.message).join(' '));$('announcement').textContent='Source unavailable. No search results were reported.';return;}
 const c=r.counts;const rows=r.records.filter(x=>x.status===state.group);const totalPages=Math.max(1,Math.ceil(rows.length/size));state.page=Math.min(state.page,totalPages-1);
 $('announcement').textContent=`${c.confirmed} match your search · ${c.possible} have missing details`;
 $('confirmed-tab').textContent=`Matches your search (${c.confirmed})`;$('possible-tab').textContent=`Missing details (${c.possible})`;for(const group of ['confirmed','possible']){const b=$(group+'-tab');b.classList.toggle('active',state.group===group);b.setAttribute('aria-pressed',String(state.group===group));}
 $('coverage').hidden=false;$('coverage').textContent=(r.cursor?'More results available. ':'')+'You’re exploring sample records. Check current costs and availability with the provider.';
 $('audit').hidden=false;const audit=$('audit-content');audit.replaceChildren();for(const line of [`Retrieved: ${new Date(r.retrieved_at).toISOString()} (snapshot, not a live source refresh)`,`Terms: ${r.terms.join(' · ')}`,`Local filters: ${JSON.stringify(r.filters)}`,`Pages read: ${c.pages_read} · Raw rows: ${c.raw_rows} · Repeats: ${c.repeat_rows} · Unique matches: ${c.unique_matches}`,`Exclusions: ${c.exclusions} · Unresolved filter values: ${c.unresolved_values} · Unknown costs: ${c.unknown_costs}`,`Source rows: ${c.source_rows} · Coverage: ${r.coverage}`])audit.append(el('p',line));if(r.excluded.length){const d=el('details');d.append(el('summary','Inspect excluded records'));for(const x of r.excluded)d.append(el('p',`${x.title} — ${x.exclusion_reasons.join(', ')}`));audit.append(d);}
 $('stats').replaceChildren();for(const [value,label]of [[c.unique_matches,'UNIQUE FETCHED'],[c.repeat_rows,'REPEAT ROWS'],[c.possible,'TO VERIFY'],[c.pages_read,'PAGES READ']]){const box=el('div',undefined,'stat');box.append(el('strong',String(value)),el('span',label));$('stats').append(box);}
 $('group-note').textContent=state.group==='possible'?'These programs match your topic, but a fact needed to check your preferences is missing. Each card says what still needs checking.':'These programs meet the criteria you searched for. This does not confirm enrollment availability, funding, or your eligibility. Other facts may still be unknown.';
 const cards=$('cards');cards.replaceChildren();if(!rows.length){const empty=el('div',undefined,'empty');empty.append(el('h3',state.group==='confirmed'?'No programs meet every preference yet.':'No programs with missing preference details.'),el('p',state.group==='confirmed'&&c.possible?'Open “Missing details” to see programs that may fit.':'Edit your terms or filters, or fetch remaining results.'));cards.append(empty);}else rows.slice(state.page*size,(state.page+1)*size).forEach(x=>cards.append(card(x)));
 $('page-label').textContent=`Page ${state.page+1} of ${totalPages}`;$('prev').disabled=state.page===0;$('next-page').disabled=state.page>=totalPages-1;$('more').hidden=!r.cursor;$('export-raw').disabled=false;$('export-filtered').disabled=false;tray();}
async function more(){if(state.busy||!state.result?.cursor)return;busy(true);error('');try{state.result=await api('next',{search_id:state.result.search_id,cursor:state.result.cursor});render();}catch(e){error(e.message);}finally{busy(false);}}
async function compare(){if(state.busy)return;busy(true);error('');try{const r=await api('compare',{search_id:state.result.search_id,ids:[...state.selected]});const table=el('table'),head=el('thead'),row=el('tr');row.append(el('th','Program'));r.records.forEach(x=>row.append(el('th',x.title)));head.append(row);table.append(head);const body=el('tbody');const names={provider:'Provider',leads_to:'Credential / outcome',address:'Location',format_raw:'Format (original)',duration_raw:'Duration (original)',cost_raw:'Published price',wioa_approval:'Program approval',funding:'Funding',next_start:'Next start',entry:'Entry requirements',source_details:'Collected source details'};for(const field of r.fields){const tr=el('tr');tr.append(el('th',names[field]||field));r.records.forEach(x=>tr.append(el('td',field==='source_details'?sourceDetailsText(x[field]):x[field]??'Unknown')));body.append(tr);}for(const field of ['Source','Why it matches','Missing filter evidence']){const tr=el('tr');tr.append(el('th',field));r.records.forEach(x=>tr.append(el('td',field==='Source'?sourceText(x):field==='Why it matches'?JSON.stringify(x.match_evidence):x.unresolved.map(fieldName).join(', ')||'None for the applied filters')));body.append(tr);}table.append(body);$('comparison-content').replaceChildren(table);$('inquiry').value=`Hello, I’m interested in ${r.records.map(x=>x.title).join('; ')}. Could you confirm current availability, the next start date, delivery format, credential, total tuition and fees, and entry requirements? Is sponsored access or funding available, and what are the eligibility and application steps? Thank you.`;$('comparison').showModal();}catch(e){error(e.message);}finally{busy(false);}}
async function download(scope){try{const blob=await api('export',{search_id:state.result.search_id,scope,ids:[...state.selected]},true);const url=URL.createObjectURL(blob),a=el('a');a.href=url;a.download=`training-${scope}.csv`;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){error(e.message);}}
$('add-term').onclick=()=>addTerm();$('search-form').onsubmit=search;$('goal-form').onsubmit=planGoal;$('example').onclick=()=>startExample('free');$('free').onchange=()=>{if($('free').checked)$('cost').value='0';};$('cost').oninput=()=>{$('free').checked=$('cost').value==='0';};$('prev').onclick=()=>{state.page--;render();};$('next-page').onclick=()=>{state.page++;render();};for(const group of ['confirmed','possible'])$(group+'-tab').onclick=()=>{state.group=group;state.page=0;render();};$('more').onclick=more;$('compare').onclick=compare;$('clear-selection').onclick=()=>{state.selected.clear();render();};$('close-compare').onclick=()=>$('comparison').close();$('export-raw').onclick=()=>download('raw');$('export-filtered').onclick=()=>download('filtered');$('export-selected').onclick=()=>download('selected');$('copy-inquiry').onclick=async()=>{try{await navigator.clipboard.writeText($('inquiry').value);$('copy-status').textContent='Copied. You can send this independently.';}catch{$('inquiry').select();$('copy-status').textContent='Select and copy the inquiry text.';}};$('reset').onclick=async()=>{if(state.busy)return;busy(true);try{await api('reset',{});clearView('Session reset. Search to start again.');busy(false);}catch(e){error(e.message);busy(false);}};
addTerm('');fetch('/api/config').then(r=>r.json()).then(c=>{
 $('privacy-note').textContent='Your question stays on this computer. Review the suggested search before exploring the samples.';
}).catch(()=>error('The app server is unavailable.'));

function clearView(message){
 state.result=null;state.selected.clear();state.page=0;state.group='confirmed';
 $('compare-tray').hidden=true;$('comparison').close();$('comparison-content').replaceChildren();$('inquiry').value='';
 $('goal-form').reset();$('search-form').reset();$('terms').replaceChildren();addTerm('');
 $('plan-note').hidden=true;$('plan-actions').hidden=true;$('plan-note').textContent='';$('results').hidden=true;$('refinements').open=false;error('');
 $('cards').replaceChildren(el('p',message,'empty'));
 for(const id of ['export-raw','export-filtered','prev','next-page'])$(id).disabled=true;
 for(const id of ['more','audit','coverage'])$(id).hidden=true;
 $('stats').replaceChildren();$('audit-content').replaceChildren();$('page-label').textContent='';$('group-note').textContent='';
 $('confirmed-tab').textContent='Matches your search';$('possible-tab').textContent='Missing details';
 $('announcement').textContent=message;
}
// Browser state follows the same inactivity lifetime as the session and cookies.
let lastActivity=Date.now();
for(const event of ['pointerdown','keydown','input'])document.addEventListener(event,()=>{lastActivity=Date.now();},{passive:true});
setInterval(async()=>{if(Date.now()-lastActivity>=30*60*1000&&!state.busy){lastActivity=Date.now();clearView('Session cleared after 30 minutes of inactivity. Search to start again.');try{await api('reset',{});}catch{}}},15000);

$('run-plan').onclick=search;
$('edit-plan').onclick=()=>{$('refinements').open=true;$('refinements').scrollIntoView({behavior:'smooth',block:'start'});$('terms').querySelector('input').focus();};
function startExample(kind){
 if(state.busy)return;
 const goals={it:'I want to get into IT',health:'I’m interested in healthcare',free:'Can I get Pluralsight courses online for free?'};
 $('goal').value=goals[kind];planGoal(null,true);
}
for(const button of document.querySelectorAll('[data-starter]'))button.onclick=()=>startExample(button.dataset.starter);

function fieldName(field){return {price_usd:'price',format:'delivery format',weeks:'duration',funding:'funding',address:'location',provider:'provider'}[field]||field;}
function sourceDetailsText(data){return data?data.evidence.map(e=>`${e.label} (${e.scope}): ${e.text}\n${e.url}`).join('\n\n')+'\nRetrieved: '+data.retrieved_at:'Not collected';}
function sourceLink(label,url){const a=el('a',label);a.href=url;a.target='_blank';a.rel='noopener';return a;}
function showSourceDetails(panel,data){
 panel.replaceChildren();panel.append(el('h4','From the provider’s source'),el('p','Retrieved '+new Date(data.retrieved_at).toLocaleString(),'hint'));
 panel.append(el('p',data.note,'source-scope'));
 const scopeNames={course:'Course information',course_location:'Course · regional class',provider:'Provider-wide information',pathway:'Pathway information',document_page:'Document page context'};
 for(const evidence of data.evidence){const box=el('div',undefined,'source-fact');box.append(el('strong',evidence.label),el('small',scopeNames[evidence.scope]||evidence.scope),el('p',evidence.text),sourceLink('Source ↗',evidence.url));panel.append(box);}
 if(!data.evidence.length)panel.append(el('p','The page was retrieved, but reliable course details could not be extracted. Open the original source to inspect it.'));
 for(const warning of data.warnings)panel.append(el('p',warning,'source-scope'));
 const links=el('details');links.append(el('summary','Documents & next steps'));
 for(const doc of data.documents){const p=el('p');p.append(sourceLink(doc.title,doc.url));links.append(p);}
 for(const link of data.links){const p=el('p');p.append(sourceLink(link.label,link.url));links.append(p);}panel.append(links);
}
async function loadSourceDetails(record,button,panel){
 if(state.busy)return;busy(true);button.disabled=true;button.textContent='Reading the source…';error('');
 try{const data=await api('details',{search_id:state.result.search_id,record_id:record.id});record.source_details=data;showSourceDetails(panel,data);button.hidden=true;}
 catch(e){panel.replaceChildren(el('p',e.message,'source-scope'));button.textContent='Try source details again';}
 finally{button.disabled=false;busy(false);}
}

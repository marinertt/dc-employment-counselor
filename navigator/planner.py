"""Local, rule-based spaCy planner. No language model, subprocess or network calls."""
import asyncio
import re
from functools import lru_cache

import spacy
from spacy.matcher import Matcher, PhraseMatcher
from spacy.util import filter_spans

from .core import Filters, Plan, SearchRequest, load_curated, load_listing, norm

# Aliases are vocabulary rules, not claims about the courses or eligibility.
TOPICS = {
    'technology': (['information technology', 'technology', 'tech', 'computer', 'computers', 'it support', 'it training', 'it career', 'it courses'], ['technology', 'computer', 'cyber']),
    'healthcare': (['healthcare', 'health care', 'health', 'medical'], ['health', 'medical', 'nursing']),
    'nursing': (['nursing', 'nurse', 'nurses', 'nursing assistant', 'cna'], ['nursing', 'nurse', 'CNA']),
    'cybersecurity': (['cybersecurity', 'cyber security', 'cyber'], ['cybersecurity', 'cyber security']),
    'accounting': (['accounting', 'accountant', 'bookkeeping'], ['accounting', 'bookkeeping']),
    'construction': (['construction', 'building trades', 'skilled trades'], ['construction', 'carpentry', 'electrical']),
    'carpentry': (['carpentry', 'carpenter', 'woodworking'], ['carpentry', 'carpenter']),
    'electrical': (['electrician', 'electrical'], ['electrical', 'electrician']),
    'programming': (['programming', 'coding', 'software development'], ['programming', 'software', 'coding']),
    'data': (['data analysis', 'data analytics', 'data science'], ['data analysis', 'data analytics', 'data science']),
    'hospitality': (['hospitality', 'hotel', 'hotels'], ['hospitality', 'hotel']),
    'culinary': (['culinary', 'cooking', 'chef'], ['culinary', 'cooking']),
    'driving': (['truck driving', 'cdl', 'commercial driving'], ['CDL', 'truck', 'commercial driving']),
    'a_plus': (['a+', 'a+ certification', 'a plus certification'], ['A+']),
}
FORMATS = {'online': ['online', 'remote', 'virtual', 'from home'],
           'classroom': ['classroom', 'in person', 'in-person', 'on campus'],
           'hybrid': ['hybrid', 'blended']}
LOCATIONS = {'DC': ['washington', 'washington dc', 'washington d.c.', 'dc', 'district of columbia'], 'Maryland': ['maryland'],
             'Virginia': ['virginia'], 'Arlington': ['arlington'], 'Alexandria': ['alexandria']}
NUMBERS = dict(zip('zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty'.split(), range(21)))
FILLER = {'want', 'wants', 'looking', 'look', 'find', 'interested', 'learn', 'learning', 'study', 'studying',
          'training', 'train', 'program', 'programs', 'course', 'courses', 'career', 'careers', 'job', 'jobs',
          'start', 'starting', 'get', 'getting', 'help', 'need', 'like', 'work', 'working', 'become', 'sure',
          'know', 'skill', 'skills', 'please', 'something', 'next', 'step', 'steps', 'switch', 'change', 'new'}


class LocalPlanner:
    def __init__(self):
        self.nlp = spacy.blank('en')
        self.phrases = PhraseMatcher(self.nlp.vocab, attr='LOWER')
        for topic, (aliases, _) in TOPICS.items():
            self.add('topic:'+topic, aliases)
        for name, aliases in FORMATS.items():
            self.add('format:'+name, aliases)
        for name, aliases in LOCATIONS.items():
            self.add('location:'+name, aliases)
        self.add('free', ['free', 'no tuition', 'tuition free', 'tuition-free', 'no cost', 'zero cost'])
        self.add('funding', ['funded', 'funding available', 'funding confirmed', 'financial assistance', 'financial aid'])
        providers = {r['provider'] for r in load_listing()+load_curated()}
        for provider in sorted(providers):
            self.add('provider:'+provider, [provider])
        for provider, aliases in {'Pluralsight':['pluralsight'], 'Per Scholas':['per scholas', 'perscholas'],
                                  'UDC':['udc', 'university of the district of columbia'], 'Byte Back':['byte back']}.items():
            self.add('provider:'+provider, aliases)
        self.tokens = Matcher(self.nlp.vocab)
        self.tokens.add('IT', [[{'TEXT':'IT'}]])
        self.tokens.add('duration', [[{'LIKE_NUM':True}, {'LOWER':{'IN':['week','weeks','month','months']}}]])
        self.tokens.add('price', [[{'TEXT':'$'}, {'LIKE_NUM':True}],
                                  [{'LIKE_NUM':True}, {'LOWER':{'IN':['dollar','dollars','usd']}}]])

    def add(self, label, aliases):
        self.phrases.add(label, [self.nlp.make_doc(alias) for alias in aliases])

    def parse(self, goal, mode='sample'):
        if mode not in ('sample', 'live') or not goal.strip() or len(goal)>4000:
            raise ValueError('Describe a training topic in 1–4,000 characters.')
        if re.search(r'https?://|www\.', goal, re.I):
            raise ValueError('Describe a skill or provider rather than entering a URL.')
        if re.search(r'(?:\$\s*[-−]\s*\d|[-−]\s*\d+(?:\.\d+)?\s*(?:weeks?|months?|dollars?|usd)\b)', goal, re.I):
            raise ValueError('Price and duration limits cannot be negative.')
        doc = self.nlp.make_doc(goal)
        # Exclusion scope ends at punctuation or a new preference/contrast clause.
        excluded_ranges = []
        for match in re.finditer(r"\b(?:do not want|don['’]t want|not interested in|not|no|without|excluding|except|avoid)\s+([^,;.?!]+)", goal, re.I):
            text = match.group(1)
            if re.match(r'(?:sure|more than|longer than|cost|tuition|fees)\b', text, re.I):
                continue
            end = re.split(r'\b(?:but|with|within|under|instead|online|remote)\b', text, maxsplit=1, flags=re.I)[0]
            if end.strip():
                excluded_ranges.append((match.start(), match.start(1)+len(end), end.strip()))
            elif re.match(r'(?:online|remote)\b', text, re.I):
                raise ValueError('For delivery preferences, specify classroom, online, or hybrid instead of “not online”.')
        def negative(span):
            return any(a <= span.start_char < b for a,b,_ in excluded_ranges)

        spans = filter_spans([doc[start:end] for _, start, end in self.phrases(doc)])
        # Recover labels from the phrase matches; longest spans win overlaps.
        labels = {(start,end):self.nlp.vocab.strings[key] for key,start,end in self.phrases(doc)}
        topics, providers, formats, locations, exclusions = [], [], [], [], []
        f = {}
        consumed = set()
        for span in spans:
            label = labels[(span.start,span.end)]
            consumed.update(range(span.start,span.end))
            kind, _, value = label.partition(':')
            if negative(span):
                if kind in ('format','location','free','funding'):
                    raise ValueError('Please state a positive delivery, location or funding preference, or adjust it in Refine search.')
                continue
            if kind == 'topic': topics.append(value)
            elif kind == 'provider': providers.append(value)
            elif kind == 'format': formats.append(value)
            elif kind == 'location': locations.append(value)
            elif kind == 'free': f['max_cost_usd']=0
            elif kind == 'funding': f['funding']='confirmed'
        for key,start,end in self.tokens(doc):
            label = self.nlp.vocab.strings[key]
            span = doc[start:end]
            if label=='IT':
                consumed.update(range(start,end))
                if negative(span): exclusions.extend(TOPICS['technology'][1])
                else: topics.append('technology')
                continue
            if negative(span):
                raise ValueError('Please state the maximum price or duration directly, for example “up to 12 weeks”.')
            before = norm(doc[max(0,start-5):start].text)
            if re.search(r'\b(?:at least|over|more than|minimum)\s*$', before) and not before.endswith('no more than'):
                raise ValueError('Only maximum price and duration limits are supported. Try “up to 12 weeks” or “under $500”.')
            if start>0 and doc[start-1].text in ('-', '−'):
                raise ValueError('Price and duration limits cannot be negative.')
            raw = next(token.text for token in span if token.like_num)
            value = NUMBERS.get(raw.casefold())
            if value is None:
                try: value=float(raw.replace(',',''))
                except ValueError: raise ValueError('Use a numeric price or duration, such as $500 or 12 weeks.') from None
            consumed.update(range(start,end))
            field='max_cost_usd' if label=='price' else 'max_weeks'
            if label=='duration' and span[-1].lower_ in ('month','months'):
                value *= 52/12
            f[field]=min(f.get(field,value),value)

        for a,b,text in excluded_ranges:
            tokens = [t.text for t in self.nlp.make_doc(text) if not t.is_stop and not t.is_punct and t.lower_ not in FILLER]
            phrase = ' '.join(tokens).strip()
            if phrase:
                aliases = next((terms for aliases, terms in TOPICS.values() if norm(phrase) in [norm(alias) for alias in aliases]), None)
                exclusions.extend(aliases or [phrase[:80]])
            for t in doc:
                if a <= t.idx < b: consumed.add(t.i)
        # Specific nursing/cyber topics take precedence over their broad families.
        topics=list(dict.fromkeys(topics))
        if 'nursing' in topics and 'healthcare' in topics: topics.remove('healthcare')
        if any(t in topics for t in ('cybersecurity','programming','data','a_plus')) and 'technology' in topics: topics.remove('technology')
        providers=list(dict.fromkeys(providers))
        if len(set(formats))>1 or len(set(locations))>1:
            raise ValueError('Choose one delivery preference and one location, or leave them open in Refine search.')
        if formats: f['format']=formats[0]
        if locations: f['location']=locations[0]
        if len(providers)==1: f['provider']=providers[0]
        if exclusions: f['exclusions']=list(dict.fromkeys(exclusions))[:10]
        terms=providers or [term for topic in topics for term in TOPICS[topic][1]]
        explanations=[]
        if topics or providers:
            remaining=[t.text for t in doc if t.i not in consumed and not t.is_stop and not t.is_punct and not t.is_space
                       and t.lower_ not in FILLER and t.lower_ not in ('budget','maximum','max','tuition','cost','price','fees','month','months','week','weeks')]
            if remaining:
                explanations.append('I haven’t applied these details: '+', '.join(remaining)+'. Check them with the provider or refine the search.')
        if not terms:
            words=[t.text for t in doc if t.i not in consumed and not t.is_stop and not t.is_punct and not t.is_space
                   and not t.like_num and t.lower_ not in FILLER]
            if not words:
                raise ValueError('What kind of work or skill interests you? Try IT, nursing, accounting, or a provider name.')
            if len(words)>5:
                raise ValueError('I couldn’t identify a clear training topic. Try a skill, job title, or provider, then add your preferences.')
            terms=[' '.join(words)]
            explanations.append('I’ll search the topic words I recognized; review them before searching.')
        terms=list(dict.fromkeys(terms))
        if len(terms)>3:
            if len(topics)>1 or len(providers)>3:
                raise ValueError('Please focus on one training topic or up to three providers at a time.')
            terms=terms[:3]
        result=Plan(terms=terms,filters=Filters(**f),explanations=explanations)
        SearchRequest(mode=mode,terms=result.terms,filters=result.filters)
        explanations.append('I’ll look for '+', '.join(f'“{term}”' for term in terms)+'.')
        if f.get('max_cost_usd')==0:
            explanations.append('Free access must be confirmed; unknown prices will stay under Missing details.')
        if f.get('format'): explanations.append('Delivery preference: '+f['format']+'.')
        if f.get('max_cost_usd',0)>0: explanations.append(f"Maximum published price: ${f['max_cost_usd']:g}.")
        if 'max_weeks' in f: explanations.append(f"Maximum duration: {f['max_weeks']:g} weeks (months use 52/12 weeks).")
        if f.get('location'): explanations.append('Location: '+f['location']+'.')
        if f.get('exclusions'): explanations.append('Exclude: '+', '.join(f['exclusions'])+'.')
        return dict(terms=result.terms,filters=result.filters.model_dump(exclude_none=True),
                    explanations=explanations,planner='spacy',parser_version='1.0',
                    collection='listing' if providers and all(any(norm(p) in norm(r['provider']) for r in load_listing()) for p in providers) else 'curated')


@lru_cache(maxsize=1)
def get_planner():
    return LocalPlanner()


async def plan(goal, mode='sample'):
    return await asyncio.to_thread(get_planner().parse, goal, mode)

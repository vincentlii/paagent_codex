"""Append-only market observations, owned by Host; readers never create a DB."""
import hashlib
import json
import sqlite3
from collections import defaultdict,Counter
from contextlib import closing
from pathlib import Path


def _json(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


class ForwardObservationStore:
    def __init__(self,path):
        self.path=Path(path)
        self._cache={}

    def _invalidate(self):
        self._cache.clear()

    def _append(self,table,identity,value):
        self._invalidate()
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=2)) as db,db:
            db.execute(f'CREATE TABLE IF NOT EXISTS {table} (digest TEXT PRIMARY KEY,identity TEXT NOT NULL,body TEXT NOT NULL)')
            db.execute(f'INSERT OR IGNORE INTO {table} VALUES (?,?,?)',(_digest(value),identity,_json(value)))

    def _rows(self,table,identity=None):
        key=(table,identity)
        if key in self._cache:
            return self._cache[key]
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as db:
            if not db.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' AND name=?',(table,)).fetchone():
                return []
            limit=100001 if table=='forward_quote_pairs_v1' else 20000
            self._cache[key]=[json.loads(r[0]) for r in db.execute(f'SELECT body FROM {table} '
                +('WHERE identity=? ' if identity is not None else '')+f'ORDER BY rowid DESC LIMIT {limit}',
                (identity,) if identity is not None else ())]
            return self._cache[key]

    def append_path(self,identity,bars):
        if (identity.get('execution_venue')!='OKX_DEMO' or identity.get('verified') is not True
                or not isinstance(identity.get('inst_id'),str)):
            raise ValueError('unverified_execution_path')
        self._append_bars('forward_path_bars_v1',identity['inst_id'],identity,bars)

    def _append_bars(self,table,key,identity,bars):
        self._invalidate()
        values=[]
        for bar in bars:
            if bar.get('closed') is not True or type(bar.get('observed_at_ms')) is not int:
                raise ValueError('unconfirmed_execution_path')
            core=dict(bar,**identity)
            known=core.pop('observed_at_ms')
            values.append((_digest(core),key,_json(core|dict(observed_at_ms=known))))
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=2)) as db,db:
            db.execute(f'CREATE TABLE IF NOT EXISTS {table} (digest TEXT PRIMARY KEY,identity TEXT NOT NULL,body TEXT NOT NULL)')
            db.executemany(f'INSERT OR IGNORE INTO {table} VALUES (?,?,?)',values)

    def append_source_path(self,task,*,observed_at_ms):
        bars=[dict(ts_open=int(b.ts_open),duration_ms=3_600_000,open=b.open,high=b.high,low=b.low,
            close=b.close,closed=b.closed,observed_at_ms=observed_at_ms) for b in task.payload.frame.bars
            if b.closed and int(b.ts_open)+3_600_000<=observed_at_ms]
        self._append_bars('forward_source_bars_v1',task.symbol,
            dict(source='binance_usdm',venue=task.venue,symbol=task.symbol),bars)

    def append_source_bars(self,*,symbol,venue,bars):
        from pa_agent.execution.demo_contracts import MAPPINGS
        if venue!='BINANCE' or symbol not in MAPPINGS:
            raise ValueError('source_path_identity_mismatch')
        self._append_bars('forward_source_bars_v1',symbol,
            dict(source='binance_usdm',venue=venue,symbol=symbol),bars)

    def read_source_path(self,symbol):
        return self._rows('forward_source_bars_v1',symbol)

    def read_path(self,inst_id):
        return self._rows('forward_path_bars_v1',inst_id)

    def append_review(self,review):
        """Host explicitly persists the public fact projection, never a reader side effect."""
        value=dict(review)
        value['review']={k:v for k,v in (value.get('review') or {}).items() if k!='observed_at_ms'}
        self._append('forward_trade_reviews_v1',value['task_id'],value)

    def append_pair(self,cohort_id,pair):
        self._invalidate()
        value=dict(pair,cohort_id=cohort_id)
        # Valid books use exchange event identity, not sampling clock, to deduplicate.
        key={k:v for k,v in value.items() if k!='observed_at_ms'} if pair.get('comparable') else value
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=2)) as db,db:
            db.execute('CREATE TABLE IF NOT EXISTS forward_quote_pairs_v1 ('
                'digest TEXT PRIMARY KEY,identity TEXT NOT NULL,body TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO forward_quote_pairs_v1 VALUES (?,?,?)',
                (_digest(key),cohort_id,_json(value)))

    def pair_summary(self):
        groups=defaultdict(list)
        rows=self._rows('forward_quote_pairs_v1')
        truncated=len(rows)>100000
        for row in rows[:100000]:
            groups[(row['cohort_id'],row['source_symbol'],row['target_inst_id'])].append(row)
        result=[]
        for (cohort,source,target),rows in sorted(groups.items()):
            values=sorted(float(r['synchronous_basis_bps']) for r in rows if r.get('comparable'))
            def percentile(q):
                if not values:
                    return None
                position=(len(values)-1)*q
                low=int(position)
                return values[low]+(values[min(low+1,len(values)-1)]-values[low])*(position-low)
            result.append(dict(cohort_id=cohort,source_symbol=source,target_inst_id=target,
                sample_count=len(values),unknown_count=len(rows)-len(values),
                unknown_reasons=dict(Counter(r.get('reason') for r in rows if not r.get('comparable'))),
                p05_bps=percentile(.05),p50_bps=percentile(.5),p95_bps=percentile(.95),
                scope='time_comparable_public_books_not_fill_benchmark',bounded_recent_limit=100000,truncated=truncated))
        return result

    def closest_pair(self,cohort,source,target,*,at_ms,now_ms):
        candidates=[r for r in self._rows('forward_quote_pairs_v1') if r.get('comparable') is True
            and (r.get('cohort_id'),r.get('source_symbol'),r.get('target_inst_id'))==(cohort,source,target)
            and r.get('observed_at_ms',now_ms+1)<=now_ms and abs(r['observed_at_ms']-at_ms)<=5000]
        if not candidates:
            return None
        row=min(candidates,key=lambda r:(abs(r['observed_at_ms']-at_ms),r['observed_at_ms']))
        return {k:row[k] for k in ('protocol','observed_at_ms','source_price_time_ms','target_price_time_ms',
            'quote_skew_ms','synchronous_basis_bps','source_symbol','target_inst_id','comparable') if k in row}

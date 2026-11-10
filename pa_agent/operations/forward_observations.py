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
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with closing(sqlite3.connect(self.path,timeout=2)) as db,db:
            self._insert_pair(db,cohort_id,pair)
        self._invalidate()

    @staticmethod
    def _insert_pair(db,cohort_id,pair,*,known_by_ms=None):
        value=dict(pair,cohort_id=cohort_id)
        if known_by_ms is not None:
            value['known_by_ms'] = known_by_ms
        # Valid books use exchange event identity, not sampling clock, to deduplicate.
        receipt_fields = {'observed_at_ms', 'source_received_at_ms', 'target_received_at_ms', 'known_by_ms'}
        key={k:v for k,v in value.items() if k not in receipt_fields} if pair.get('comparable') else value
        db.execute('CREATE TABLE IF NOT EXISTS forward_quote_pairs_v1 ('
            'digest TEXT PRIMARY KEY,identity TEXT NOT NULL,body TEXT NOT NULL)')
        db.execute('INSERT OR IGNORE INTO forward_quote_pairs_v1 VALUES (?,?,?)',
            (_digest(key),cohort_id,_json(value)))

    def append_snapshot_quote(self, task, pair, *, frozen_at_ms):
        """Store only the first freeze observation for this immutable task identity."""
        from pa_agent.execution.demo_contracts import MAPPINGS

        bar = max(task.payload.frame.bars, key=lambda b: int(b.ts_open))
        source_close = int(bar.ts_open) + 3_600_000
        sampled = pair['observed_at_ms']
        if (task.source != 'binance_usdm' or task.venue != 'BINANCE' or task.timeframe != '1h'
                or not bar.closed or pair.get('protocol') != 'dual_book_comparison_v2'
                or pair.get('source_symbol') != task.symbol or pair.get('target_inst_id') != MAPPINGS.get(task.symbol)
                or not source_close <= task.created_at_ms <= sampled <= frozen_at_ms):
            raise ValueError('snapshot_quote_identity_or_clock_mismatch')
        if pair.get('comparable') and any(frozen_at_ms-pair[k] > pair['max_age_ms'] for k in
                                       ('source_price_time_ms','target_price_time_ms')):
            pair = dict(pair, comparable=False, synchronous_basis_bps=None, reason='quote_stale_at_freeze')
        value = dict(protocol='frozen_task_market_quote_v1', task_id=task.task_id, snapshot_hash=task.snapshot_hash,
            cohort_id=task.cohort_id, frozen_at_ms=frozen_at_ms, source_close_ms=source_close,
            source_close_price=str(bar.close), pair=pair)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS forward_frozen_quotes_v1 '
                       '(identity TEXT PRIMARY KEY, body TEXT NOT NULL)')
            inserted = db.execute('INSERT OR IGNORE INTO forward_frozen_quotes_v1 VALUES (?,?)',
                                  (task.task_id, _json(value)))
            if inserted.rowcount:
                self._insert_pair(db, task.cohort_id, pair, known_by_ms=frozen_at_ms)
        self._invalidate()

    def snapshot_quotes(self):
        return {row['task_id']:row for row in self._rows('forward_frozen_quotes_v1')}

    def pair_summary(self, *, now_ms=None):
        groups=defaultdict(list)
        rows=self._rows('forward_quote_pairs_v1')
        truncated=len(rows)>100000
        for row in rows[:100000]:
            if now_ms is not None and row.get('known_by_ms', row['observed_at_ms']) > now_ms:
                continue
            groups[(row['cohort_id'],row['source_symbol'],row['target_inst_id'],row['protocol'])].append(row)
        result=[]
        for (cohort,source,target,protocol),rows in sorted(groups.items()):
            values=sorted(float(r['synchronous_basis_bps']) for r in rows if r.get('comparable'))
            def percentile(q):
                if not values:
                    return None
                position=(len(values)-1)*q
                low=int(position)
                return values[low]+(values[min(low+1,len(values)-1)]-values[low])*(position-low)
            result.append(dict(cohort_id=cohort,source_symbol=source,target_inst_id=target,protocol=protocol,
                sample_count=len(values),unknown_count=len(rows)-len(values),
                unknown_reasons=dict(Counter(r.get('reason') for r in rows if not r.get('comparable'))),
                p05_bps=percentile(.05),p50_bps=percentile(.5),p95_bps=percentile(.95),
                scope='time_comparable_public_books_not_fill_benchmark',bounded_recent_limit=100000,truncated=truncated))
        return result

    def closest_pair(self,cohort,source,target,*,at_ms,now_ms):
        candidates=[r for r in self._rows('forward_quote_pairs_v1') if r.get('comparable') is True
            and (r.get('cohort_id'),r.get('source_symbol'),r.get('target_inst_id'))==(cohort,source,target)
            and r.get('known_by_ms',r['observed_at_ms'])<=now_ms and abs(r['observed_at_ms']-at_ms)<=5000]
        if not candidates:
            return None
        row=min(candidates,key=lambda r:(abs(r['observed_at_ms']-at_ms),r['observed_at_ms']))
        return {k:row[k] for k in ('protocol','observed_at_ms','source_price_time_ms','target_price_time_ms',
            'source_received_at_ms','target_received_at_ms','known_by_ms','quote_skew_ms',
            'synchronous_basis_bps','source_symbol','target_inst_id','comparable') if k in row}

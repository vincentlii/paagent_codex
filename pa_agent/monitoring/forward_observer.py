"""Bounded public-market collection outside model and order-management threads.

OKX uses x-simulated-trading=1 as the existing Demo adapter does. These are
requested-environment market API observations, never proof of actual fills.
Endpoint/flag/product matching still require on-site acceptance before use.
"""
from concurrent.futures import ThreadPoolExecutor
import logging
import time

from pa_agent.execution.demo_contracts import MAPPINGS
from pa_agent.execution.market_comparison import compare_quote_pair
from pa_agent.operations.forward_observations import ForwardObservationStore

logger=logging.getLogger(__name__)


class PublicForwardObserver:
    def __init__(self,path,*,now_ms=None,client_factory=None,analysis_db=None,horizon_bars=20):
        self.store=ForwardObservationStore(path)
        self.now_ms=now_ms or (lambda:int(time.time()*1000))
        self.client_factory=client_factory
        self.analysis_db=analysis_db
        self.horizon_bars=horizon_bars
        self._pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='pa-forward-public')
        self._future=None
        self._last_refresh=None

    def refresh(self,tasks):
        now=self.now_ms()
        if self._future is not None and not self._future.done():
            return
        if self._last_refresh is not None and now-self._last_refresh<300_000:
            return
        values=[t for t in tasks if t is not None and t.source=='binance_usdm'
            and t.venue=='BINANCE' and t.timeframe=='1h' and t.symbol in MAPPINGS]
        if not values:
            return
        self._last_refresh=now
        self._future=self._pool.submit(self._collect,values[:3])

    def _collect(self,tasks):
        import httpx
        with self._client() as client:
            for task in tasks:
                inst=MAPPINGS[task.symbol]
                self.store.append_source_path(task,observed_at_ms=self.now_ms())
                try:
                    clock=self._get(client,'https://fapi.binance.com/fapi/v1/time',params={})
                    cutoff=clock.get('serverTime')
                    if type(cutoff) is not int:
                        raise ValueError('source_clock_unavailable')
                    raw=self._get(client,'https://fapi.binance.com/fapi/v1/klines',
                        params={'symbol':task.symbol,'interval':'1h','limit':100,'endTime':cutoff},list_response=True)
                    observed=self.now_ms()
                    source_bars=[]
                    for row in raw:
                        if not isinstance(row,list) or len(row)<7:
                            raise ValueError('invalid_source_candle')
                        start,closed=int(row[0]),int(row[6])
                        if closed!=start+3_600_000-1:
                            raise ValueError('invalid_source_interval')
                        if closed<cutoff and start+3_600_000<=observed:
                            source_bars.append(dict(ts_open=start,duration_ms=3_600_000,open=row[1],high=row[2],
                                low=row[3],close=row[4],closed=True,observed_at_ms=observed))
                    self.store.append_source_bars(symbol=task.symbol,venue=task.venue,bars=source_bars)
                    if self.analysis_db is not None:
                        from pa_agent.records.audit_store import AnalysisAuditStore
                        result=AnalysisAuditStore(self.analysis_db,simulation_horizon_bars=self.horizon_bars).advance_forward_outcomes(
                            source_identity=task.payload.frame.data_metadata.get('source_identity'),symbol=task.symbol,
                            timeframe=task.timeframe,bars=source_bars,observed_at_ms=observed)
                        if not result.ok:
                            logger.warning('Forward OHLC outcome advancement unavailable for %s',task.symbol)
                except (OSError,ValueError,KeyError,TypeError,httpx.HTTPError):
                    logger.warning('Independent source outcome observation unavailable for %s',task.symbol)
                self.store.append_pair(task.cohort_id,self._collect_pair(client,task.symbol))
                try:
                    payload=self._get(client,'https://openapi.okx.com/api/v5/market/candles',
                        params={'instId':inst,'bar':'1H','limit':'100'},demo=True)
                    known=self.now_ms()
                    bars=[]
                    for row in payload['data']:
                        if not isinstance(row,list) or len(row)<9:
                            raise ValueError('invalid_target_candle')
                        if str(row[8])!='1':
                            continue
                        start=int(row[0])
                        if start+3_600_000>known:
                            raise ValueError('future_target_candle')
                        bars.append(dict(ts_open=start,duration_ms=3_600_000,open=row[1],high=row[2],
                            low=row[3],close=row[4],closed=True,observed_at_ms=known,
                            provenance='okx_market_candles_simulated_header_1'))
                    self.store.append_path(dict(execution_venue='OKX_DEMO',inst_id=inst,verified=True),bars)
                except (OSError,ValueError,KeyError,TypeError,httpx.HTTPError):
                    logger.warning('Forward target path unavailable for %s; excursions remain unknown',inst)

    def _client(self):
        import httpx
        return (self.client_factory() if self.client_factory is not None
                else httpx.Client(timeout=2,follow_redirects=False,trust_env=False))

    def capture_pair(self,symbol):
        """Use an independent public client in the Host's market-preparation worker."""
        with self._client() as client:
            return self._collect_pair(client,symbol)

    def _collect_pair(self,client,symbol):
        import httpx
        inst=MAPPINGS[symbol]
        source = target = source_received = target_received = None
        try:
            source=self._get(client,'https://fapi.binance.com/fapi/v1/ticker/bookTicker',
                params={'symbol':symbol})
            source_received=self.now_ms()
        except (OSError,ValueError,KeyError,TypeError,httpx.HTTPError):
            pass
        try:
            rows=self._get(client,'https://openapi.okx.com/api/v5/market/ticker',
                params={'instId':inst},demo=True)['data']
            target_received=self.now_ms()
            target=rows[0] if len(rows)==1 else {}
        except (OSError,ValueError,KeyError,TypeError,httpx.HTTPError):
            pass
        observed_at_ms = self.now_ms()
        if source_received is not None or target_received is not None:
            return compare_quote_pair(source,target,source_symbol=symbol,target_inst_id=inst,
                observed_at_ms=observed_at_ms,source_received_at_ms=source_received,target_received_at_ms=target_received)
        return dict(protocol='dual_book_comparison_v2',source_symbol=symbol,target_inst_id=inst,
            observed_at_ms=observed_at_ms,comparable=False,synchronous_basis_bps=None,
            reason='public_quote_collection_unavailable')

    @staticmethod
    def _get(client,url,*,params,demo=False,list_response=False):
        response=client.get(url,params=params,headers={'x-simulated-trading':'1'} if demo else {})
        response.raise_for_status()
        if len(response.content)>2*1024*1024:
            raise ValueError('market_response_too_large')
        value=response.json()
        if list_response:
            if not isinstance(value,list):
                raise ValueError('invalid_market_response')
            return value
        if not isinstance(value,dict) or (demo and (str(value.get('code'))!='0' or not isinstance(value.get('data'),list))):
            raise ValueError('invalid_market_response')
        return value

    def close(self):
        self._pool.shutdown(wait=False,cancel_futures=True)

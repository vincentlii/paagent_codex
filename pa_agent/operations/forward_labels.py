"""Confirm TP1-before-SL labels from owned fills and timely exit classification."""

import json


EXIT_CLASSIFICATION = 'exit_trigger_classification_v1'


def actual_exit_classifications(db,intent,legs,children,fills,*,now_ms):
    """Require every owned exit to have one consistent, already received TP/SL classification."""
    entries = {str(json.loads(leg['response']).get('ordId')) for leg in legs if leg['leg']=='entry'}
    exits = {str(fill['ordId']) for fill in fills if str(fill['ordId']) not in entries}
    if not exits:
        return {},'no_reconciled_exit_fills'
    parents = {leg['client_id'] for leg in legs if leg['leg']=='oco'}
    mappings = {}
    for child in children:
        oid = str(child['order_id'])
        if oid in exits and child['parent_client_id'] in parents:
            if oid in mappings and mappings[oid] != child['parent_client_id']:
                return {},'exit_order_parent_conflict'
            mappings[oid] = child['parent_client_id']
    if set(mappings)!=exits:
        return {},'exit_fills_without_tp_sl_classification'

    classifications = {oid:{} for oid in exits}
    for raw,received in db.execute('SELECT payload,at_ms FROM events WHERE intent_id=? AND kind=? '
        'AND at_ms>=? AND at_ms<=? ORDER BY id',
        (intent.content_digest,EXIT_CLASSIFICATION,intent.generated_at_ms,now_ms)):
        try:
            event = json.loads(raw)
        except (ValueError,TypeError):
            return {},'invalid_exit_classification_receipt'
        if (not isinstance(event,dict) or type(received) is not int
                or any(not isinstance(event.get(key),str) for key in
                       ('order_id','actual_side','inst_id','parent_client_id'))):
            return {},'invalid_exit_classification_receipt'
        oid = event.get('order_id')
        side = event.get('actual_side')
        if (event.get('inst_id')==intent.inst_id and oid in mappings
                and event.get('parent_client_id')==mappings[oid] and side in ('tp','sl')):
            classifications[oid].setdefault(side,received)
    if any(len(values)!=1 for values in classifications.values()):
        return {},'exit_classification_missing_or_conflicting_at_report_time'
    return {oid:next(iter(values.items())) for oid,values in classifications.items()},None


def actual_tp_first(classifications,reason,*,outcome_known_at_ms):
    if reason:
        return None,None,reason
    sides = {side for side,_ in classifications.values()}
    if len(sides)!=1:
        return None,None,'mixed_exits_without_confirmed_tp_sl_order'
    known = max(outcome_known_at_ms, *(received for _,received in classifications.values()))
    return int(sides=={'tp'}),known,None


def _bar_open_ms(value):
    if type(value) is not int or value < 0:
        return None
    stamp = value if value >= 10**12 else value*1000
    return stamp if stamp%3_600_000==0 else None


def counterfactual_tp_first(row,*,source_close_ms,now_ms):
    """Supported closed-bar TP1 paths require a strictly later, fully known exit bar."""
    if (row.get('assumption_version') not in ('closed_ohlc_tp1_v1','limit_ohlc_ttl_v1')
            or row.get('status')!='completed' or row.get('entry_status')!='filled'
            or row.get('outcome') not in ('win','loss')):
        return None,None,'no_supported_decided_tp1_path'
    entry,exit_at,through = (_bar_open_ms(row.get(k)) for k in
                             ('entry_bar_ts','exit_bar_ts','evaluated_through_ts'))
    known = row.get('updated_at_ms')
    if (any(value is None for value in (entry,exit_at,through)) or type(known) is not int
            or not source_close_ms <= entry < exit_at <= through
            or known < through+3_600_000 or now_ms is not None and known>now_ms):
        return None,None,'tp1_path_chronology_missing_or_unknown'
    return int(row['outcome']=='win'),known,None

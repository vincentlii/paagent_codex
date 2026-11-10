"""Fixed forward bootstrap rule and dependency blocks for one observation scope."""

from collections import defaultdict

def statistics_policy():
    return dict(protocol='overlapping_opportunities_v1', method='cluster_percentile', seed=0,
        samples=1000, minimum_blocks=10, opportunity='source_close_to_max_entry_expiry_and_verified_exit',
        overlap='same_asset_half_open_transitive', shared_shock='same_source_close_within_frozen_window',
        weighting='one_weight_per_first_accepted_source_close')


def dependency_end_ms(close, status, *, expires=None, exit_ms=None):
    if status == 'no_trade':
        return close
    if type(expires) is not int or expires <= close:
        return None
    if status == 'entry_not_filled':
        return expires
    if status == 'closed' and type(exit_ms) is int and exit_ms >= close:
        return max(expires, exit_ms)
    return None


def assign_dependency_blocks(rows):
    """Annotate report rows in one declared scope; preserve their outcomes and weights."""
    ordered = sorted(rows, key=lambda r:(r['source_close_ms'],r['episode_id']))
    parents = list(range(len(ordered)))

    def root(i):
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    def join(a,b):
        a,b = root(a),root(b)
        parents[max(a,b)] = min(a,b)

    active_assets = {}
    close_members = {}
    for i,row in enumerate(ordered):
        close, end, asset = row['source_close_ms'],row['dependency_end_ms'],row['asset_key']
        join(i,close_members.setdefault(close,i))
        previous = active_assets.get(asset)
        if previous is not None and close < previous[0]:
            join(i,previous[1])
        if end is not None and (previous is None or end > previous[0]):
            active_assets[asset] = (end,i)

    bounds = {}
    for i,row in enumerate(ordered):
        key = root(i)
        end = row['dependency_end_ms']
        prior = bounds.get(key,end)
        bounds[key] = max(prior,end) if prior is not None and end is not None else None
    for i,row in enumerate(ordered):
        key = root(i)
        row.update(dependency_block_id=ordered[key]['episode_id'],
            dependency_block_start_ms=ordered[key]['source_close_ms'], dependency_block_end_ms=bounds[key])


def assign_episode_dependencies(groups, windows, *, coverage_start_ms, now_ms):
    """Use complete preregistered asset scopes for a single result lane."""
    by_asset = defaultdict(list)
    by_id = {}
    for window in windows:
        start = window.get('started_at_ms')
        if window.get('statistics_policy') is None or start is None or now_ms is None or start > now_ms:
            continue
        end = window.get('ended_at_ms')
        window_id = window['freeze_id']
        scopes = {tuple(pair) for pair in window['statistics_asset_scopes']}
        by_id[window_id] = (start, scopes)
        for scope in scopes:
            by_asset[scope].append((start, min(end,now_ms) if end is not None else now_ms,window_id))

    partitions = defaultdict(list)
    memberships = []
    for index,group in enumerate(groups):
        scope = (group['asset_key'],group['cohort_id'])
        keys = set()
        for row in group['episodes']:
            close = row['source_close_ms']
            key = next((window_id for start,end,window_id in by_asset[scope] if start < close <= end),index)
            row['dependency_freeze_id'] = key if isinstance(key,str) else None
            if row['dependency_freeze_id'] and row['dependency_end_ms'] is None and row['status'] in (
                    'no_trade','entry_not_filled'):
                row.update(status='ambiguous',net_r=None,fee_r=None)
            partitions[key].append(row)
            keys.add(key)
        memberships.append(keys)
    for rows in partitions.values():
        assign_dependency_blocks(rows)

    statuses = {}
    for window_id,(start,scopes) in by_id.items():
        if coverage_start_ms is None or coverage_start_ms > start:
            statuses[window_id] = 'partial_frozen_window_coverage'
            continue
        complete_scopes = {(g['asset_key'],g['cohort_id']) for g,keys in zip(groups,memberships,strict=True)
            if window_id in keys and g['denominator_status']=='registered_active_window'}
        bounds = all(row['dependency_end_ms'] is not None for row in partitions[window_id])
        statuses[window_id] = 'registered' if scopes==complete_scopes and bounds else 'dependency_scope_incomplete'
    return statuses

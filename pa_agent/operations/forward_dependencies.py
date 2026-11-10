"""Fixed forward bootstrap rule and dependency blocks for one observation scope."""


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

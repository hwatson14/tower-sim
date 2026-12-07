"""Cold adapters. Account level snapshots are separate from game data and stay local."""
from dataclasses import dataclass, field
from types import MappingProxyType
from datetime import datetime
from .compiled_catalog import TrackId, _level


def _timestamp(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('snapshot timestamp must include timezone')
    return result


@dataclass(frozen=True)
class AccountLevels:
    source: str
    captured_at: str
    catalog_version: str
    game_version: int
    levels: object
    profile_id: str | None = None
    module_preset_id: int | None = None
    module_inputs: object = field(default_factory=dict)

    def __post_init__(self):
        _timestamp(self.captured_at)
        object.__setattr__(self, 'levels', MappingProxyType(dict(self.levels)))
        object.__setattr__(self, 'module_inputs', MappingProxyType(dict(self.module_inputs)))

    def state(self, required=None):
        ids = tuple(self.levels) if required is None else tuple(required)
        missing = set(ids) - self.levels.keys()
        if missing:
            raise ValueError(f'missing account levels: {sorted(missing)}')
        return {k.prefix+'/level': self.levels[k] for k in ids}


def from_rend_batches(catalog, batches, *, before_data_at, after_data_at, profile_id):
    """Consume rend_catalog_entry result objects from an explicitly bracketed save read.

    Caller must check rend_source_info before and after the batch. Returned levels are
    not ownership/activation flags: an unowned UW can have a level zero ladder.
    """
    if _timestamp(before_data_at) != _timestamp(after_data_at):
        raise ValueError('Rend save changed during account collection')
    levels = {}
    for batch in batches:
        if batch.get('profile', {}).get('id') != profile_id:
            raise ValueError('Rend profile mismatch or absent profile')
        rows = batch.get('results', [batch])
        for row in rows:
            if not row.get('available') or row.get('catalogVersion') != catalog.version or row.get('gameVersion') != catalog.game_version:
                raise ValueError('missing or mismatched account/catalog result')
            for t in row.get('account', {}).get('tracks', []):
                k = TrackId(row['domain'], row['key'], t['track'])
                if k not in catalog.inventory:
                    raise ValueError(f'unknown account track {k}')
                n = t.get('levelInSave')
                if n is None:
                    continue
                n = _level(n)
                if k in catalog.tracks and n > catalog.tracks[k].max_level:
                    raise ValueError(f'account level exceeds catalog {k}')
                if k in levels and levels[k] != n:
                    raise ValueError(f'conflicting account level {k}')
                levels[k] = n
    return AccountLevels('Rend', before_data_at, catalog.version, catalog.game_version, levels,
                         profile_id=profile_id)


# Explicit, narrow IDS name differences. Never match by fuzzy text or base-value similarity.
_UW_ALIASES = {('Golden Tower','Multiplier'):'Bonus', ('Chrono Field','Speed Reduction'):'Slow %',
               ('Spotlight','Multiplier'):'Bonus', ('Chain Lightning','Chance'):'Chance %'}


def from_ids_state(catalog, account, *, captured_at):
    """Adapt existing input.state_builder.AccountState, with no second CSV parser.

    Initial mapping: exact lab names and ordinary UW tracks. Unknowns/locked plus
    tracks stay absent; no preset or enablement is guessed. Run legacy parser and
    state builder once outside the hot path. captured_at is the actual input snapshot
    date (not the export generation date unless they are demonstrably identical).
    """
    levels = {}
    def put(k, value):
        if k not in catalog.inventory or value is None:
            return
        n = _level(value)
        if k in catalog.tracks and n > catalog.tracks[k].max_level:
            raise ValueError(f'IDS level exceeds catalog {k}')
        if k in levels and levels[k] != n:
            raise ValueError(f'conflicting IDS level {k}')
        levels[k] = n
    for name, value in account.labs.items():
        put(TrackId('lab', name), value)
    for name, tracks in account.uw_tracks.items():
        for track in tracks:
            key = _UW_ALIASES.get((name, track.track_name), track.track_name)
            put(TrackId('ultimateWeapon', name, key), track.level)
    return AccountLevels('IDS', captured_at, catalog.version, catalog.game_version, levels)

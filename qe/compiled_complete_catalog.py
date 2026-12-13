"""Cold assembly of the complete active Rend catalog from retained range records.

The sparse original capture remains immutable. Range responses are same-source
supplements, not inferred SDK prices. Historical individual-copy costs are kept
as evidence but not offered as current upgrade prices.
"""
import json
import re
from decimal import Decimal
from pathlib import Path
from .compiled_catalog import Catalog, TrackId, _integer_amount, _level

VERSION='1.8.4'
GAME_VERSION=2026111400
SDK_COMMIT='68a25a70f4ddbcea38967abff8a549dc5504c499'
BASE_ROWS=27649
RANGE_ROWS=31303
ROW_SCHEMA=['level','cost','effectDisplay','secondaryCost']
RANGE_PARTS=('attack','health','health-regen','defense','utility','enhancements','slots','eals','ehls')
NUMERIC=re.compile(r'([-+]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)([x%]?)\Z')


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _metadata(j):
    return tuple(j.get(k) for k in ('schema_version','catalog','catalog_version','game_version'))


def load_complete_rend_catalog(base_directory, completion_directory=None):
    """Load current rebuild catalog; no network, SDK runtime or hidden fallback.

    Preserves the Rend source's recorded decimal values and integer price strings,
    which are not certified in-game. Unlock eligibility and discounts are not
    part of list-price arithmetic.
    """
    base=Path(base_directory)
    supplements=Path(completion_directory) if completion_directory is not None else base.parent/'range-completion'
    index_path=base/f'rend-catalog-index-v{VERSION}.json'
    index=_read(index_path);meta=_metadata(index)
    if meta!=(1,'rend',VERSION,GAME_VERSION):
        raise ValueError('wrong catalog version')
    entries=[]
    for p in sorted(base.glob(f'rend-*-v{VERSION}.json')):
        if p==index_path:continue
        d=_read(p)
        if _metadata(d)!=meta:raise ValueError(f'mixed source {p}')
        entries.extend(d['entries'])
    # Build/validate the original source before accepting any completion.
    initial=Catalog(index,dict(zip(('schema_version','catalog','catalog_version','game_version'),meta),entries=entries))
    if len(initial.tracks)!=639 or sum(len(t.rows) for t in initial.tracks.values())!=BASE_ROWS:
        raise ValueError('original retained inventory changed; re-audit completions')
    raw_by_id={TrackId(e['domain'],e['key'],k):t for e in entries for k,t in e['tracks'].items()}
    merged_tracks=set();added=0
    for part in RANGE_PARTS:
        p=supplements/f'rend-range-{part}-v{VERSION}.json'
        data=_read(p)
        if _metadata(data)!=meta or data.get('row_schema')!=ROW_SCHEMA or not data.get('source','').startswith('rend_upgrade_cost.cost.perLevel:'):
            raise ValueError(f'invalid range provenance/schema {p}')
        for e in data['entries']:
            k=TrackId(e['domain'],e['key'],e['track'])
            if k in merged_tracks or k not in raw_by_id or e['matchedAnchors']<2:
                raise ValueError(f'unknown, duplicate or unchecked completion {k}')
            raw=raw_by_id[k]
            if raw['maxLevel']!=e['maxLevel'] or raw['currency']!=e['currency']:
                raise ValueError(f'cap or currency mismatch {k}')
            numeric=k.domain in ('workshopAttack','workshopDefense','workshopUtility','workshopPlus') and k.track=='default'
            slot=k.domain=='moduleSlot' and k.track in ('primary','assist')
            if not (numeric or slot):raise ValueError(f'unsupported completion scope {k}')
            old={r['level'] for r in raw['levels']};new=set()
            for record in e['rows']:
                if len(record)!=4:raise ValueError('invalid range record')
                n,cost,display,secondary=record
                n=_level(n)
                if not 1<=n<=raw['maxLevel'] or n in old or n in new or not isinstance(cost,str) or not cost.isdecimal() or _integer_amount(cost) is None:
                    raise ValueError(f'overlapping or invalid range row {k} L{n}')
                r={'level':n,'cost':cost,'costBasis':'rend_range_recorded'}
                if numeric:
                    match=NUMERIC.fullmatch(display) if isinstance(display,str) else None
                    suffix='x' if k.domain=='workshopPlus' else ''
                    if not match or match.group(2)!=suffix or secondary is not None:
                        raise ValueError(f'wrong raw display unit {k} L{n}')
                    value=Decimal(match.group(1))
                    if not value.is_finite():raise ValueError('invalid effect')
                    r.update(effectValue=float(value),effectDisplay=display)
                else:
                    if display is not None or e.get('secondaryCurrency')!='coins' or not isinstance(secondary,str) or not secondary.isdecimal() or _integer_amount(secondary) is None:
                        raise ValueError(f'invalid dual currency row {k} L{n}')
                    r.update(secondaryCost=secondary,secondaryCurrency='coins')
                raw['levels'].append(r);new.add(n);added+=1
            if set(range(1,raw['maxLevel']+1))-(old|new):
                raise ValueError(f'incomplete recovered range {k}')
            raw['levels'].sort(key=lambda r:r['level'])
            raw['completion_source']='Rend same-version range-pricing records; original anchors retained'
            merged_tracks.add(k)
    if added!=RANGE_ROWS or len(merged_tracks)!=35:
        raise ValueError(f'unexpected paid range coverage {added}/{len(merged_tracks)}')
    # SDK source: costs.ts explicitly states the unlocked slot starts at 1% free.
    # Check every positive stone-price anchor, and do not price buying the slot.
    baselines=0
    for k,raw in raw_by_id.items():
        if k.domain=='module':
            raw['pricing_retired']=True
            raw['completion_source']='historical individual-copy ladder; use operating moduleSlot'
        if k.domain=='moduleSlot':
            raw['pricing_min_level']=1
            if k.track in ('multiplierEfficiency','substatEfficiency'):
                maximum=100 if k.track=='multiplierEfficiency' else 70
                rows=raw['levels']
                if raw['maxLevel']!=maximum or {r['level'] for r in rows}!=set(range(2,maximum+1)):
                    raise ValueError(f'unexpected assist stone ladder {k}')
                for r in rows:
                    n=r['level']
                    if _integer_amount(r['cost'])!=15+3*(n-2) or r.get('effectValue')!=n:
                        raise ValueError(f'assist price/percentage anchor disagreement {k}')
                rows.insert(0,{'level':1,'cost':'0','effectValue':1,'effectDisplay':'1%',
                               'costBasis':'free_after_slot_unlock'})
                raw['completion_source']=f'1% unlocked baseline only: TheTowerSDK 4.0.0 ({SDK_COMMIT}) src/data/modules/costs.ts; slot unlock excluded'
                baselines+=1
    if baselines!=8:raise ValueError('missing assist baselines')
    c=Catalog(index,dict(zip(('schema_version','catalog','catalog_version','game_version'),meta),entries=entries))
    if len(c.tracks)!=639 or sum(len(t.rows) for t in c.tracks.values())!=58960:
        raise ValueError('completed catalog row count mismatch')
    active=[t for t in c.tracks.values() if not t.pricing_retired]
    if len(active)!=607 or any(not set(range(1,t.max_level+1))<=t.rows.keys() for t in active):
        raise ValueError('active level row gaps')
    return c

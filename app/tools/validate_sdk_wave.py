"""Cold model parity against the executable, pinned JavaScript SDK."""
import json
import math
import sys
from pathlib import Path
import numpy as np
from qe.compiled_sdk_wave import SDKWaveFormula

ROOT=Path(__file__).resolve().parents[2]


def main():
    directory=Path(sys.argv[1])
    profile=ROOT/'kb/enemies/tables/sdk-wave-profile-v4.0.0.json'
    assert json.loads(profile.read_text())==json.loads((directory/'sdk-wave-profile.json').read_text())
    f=SDKWaveFormula.load(profile)
    rows=json.loads((directory/'sdk-wave-fixtures.json').read_text())
    assert len(rows)==24*29*3
    checks=0;nonfinite=0;max_relative=0.
    for ctx in ('campaign','league','testing'):
        subset=[r for r in rows if r['context']==ctx]
        tiers=np.asarray([r['tier'] for r in subset]);waves=np.asarray([r['wave'] for r in subset])
        for field,stat in [('hp','health'),('attack','attack')]:
            actual=f.raw_values(stat,tiers,waves,ctx)
            for row,value in zip(subset,actual):
                ref=row[field]
                if ref is None:
                    assert not math.isfinite(value), (stat,row,value)
                    nonfinite+=1
                else:
                    assert math.isclose(value,ref,rel_tol=3e-12,abs_tol=1e-12),(stat,row,value)
                    max_relative=max(max_relative,abs(value/ref-1) if ref else abs(value))
                    checks+=1
    print('SDK_PYTHON_PARITY '+json.dumps(dict(fixtures=len(rows),finite_checks=checks,
        matching_nonfinite=nonfinite,max_relative_error=max_relative)))


if __name__=='__main__':main()

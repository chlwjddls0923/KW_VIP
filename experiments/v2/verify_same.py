"""리팩터링 전후 결과 동일성 확인: v1 245행(공식·추가·기준선), v2 사전 등록 255행(v1·v2 코드), v2 개발 225행을 커밋된 csv와 비교.

  .venv/bin/python experiments/v2/verify_same.py [v1] [v2eval] [v2dev]

시간 열(t_parse_ms, t_perception_ms, t_ik_ms, t_wrist_ms)만 빼고 모든 열이 같아야 한다. 결과 파일은 쓰지 않는다."""
import csv, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "experiments" / "v2"))
from assist.pipeline import SceneCache, run_trial
from assist.protocol import official_trials, supplementary_trials, baseline_trials
import run_v2, protocol_v2
TIME = {"t_parse_ms", "t_perception_ms", "t_ik_ms", "t_wrist_ms"}
def load(p): return {r["trial_id"]: r for r in csv.DictReader(open(p, encoding="utf-8"))}
_METER = []
def meter_once():
    if not _METER:
        _METER.append(run_v2.Meter())          # Assistant._monitor를 한 번만 감싼다(여러 번 감싸면 훅이 중첩됨)
    return _METER[0]
def cmp(name, trials, ref, version, mode="full", extra=False):
    R = load(ref); bad = []; t0 = time.time(); meter = meter_once() if extra else None
    c = SceneCache(mode=mode, version=version)
    for t in trials:
        row, rec = (meter.run(t, c) if extra else run_trial(t, c))
        if extra: row.update({k: run_v2._cell(rec.get(k)) for k in run_v2.EXTRA})
        d = [k for k in R[t.trial_id] if k not in TIME and str(row.get(k, "")) != R[t.trial_id][k]]
        if d: bad.append((t.trial_id, d[:4]))
    c.close()
    cols = sorted({k for _, ks in bad for k in ks})
    print(f"{name}: {len(trials)} rows, diff {len(bad)} (columns {cols}) {bad[:3]} ({time.time()-t0:.0f}s)", flush=True)
which = sys.argv[1:] or ["v1", "v2eval", "v2dev"]
if "v1" in which:
    cmp("v1 official", official_trials(), ROOT/"results/official_run1/trials.csv", "v1")
    cmp("v1 supplementary", supplementary_trials(), ROOT/"results/supplementary/trials.csv", "v1")
    cmp("v1 baseline", baseline_trials(), ROOT/"results/baseline_run1/trials.csv", "v1", mode="baseline_fixed")
if "v2eval" in which:
    cmp("v2 eval (pre-registered)", protocol_v2.all_trials(), ROOT/"results/v2/eval_v2/trials.csv", "v2", extra=True)
    cmp("v1 eval (pre-registered)", protocol_v2.all_trials(), ROOT/"results/v2/eval_v1/trials.csv", "v1", extra=True)
if "v2dev" in which:
    cmp("v2 dev seen seeds", official_trials()+supplementary_trials(), ROOT/"results/v2/dev_seen_seeds/trials.csv", "v2", extra=True)

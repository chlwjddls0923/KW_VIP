"""인식 시간과 결과 비교: 같은 220장면(공식 B·V 20 + 추가 200)을 한 번 렌더링해 두고 v1 detect, v2 head 단계(detect_v2 + blue_blobs)를 3번씩 잰다.

  .venv/bin/python experiments/v2/time_perception.py before|after   결과를 임시 폴더에 저장해 전후를 비교한다."""
import hashlib, sys, time, pickle, tempfile
from pathlib import Path
import mujoco
import numpy as np
ROOT = Path(__file__).resolve().parents[2]; sys.path.insert(0, str(ROOT / "src"))
from assist.scene import Scene
from assist.camera import capture
from assist import perception as P
from assist.protocol import official_trials, supplementary_trials
# 장면이 바뀌면 영상을 다시 만들도록 장면·카메라 코드, 원본 모델, mujoco 판을 캐시 이름에 넣는다
_key = hashlib.sha256(b"".join((ROOT / f).read_bytes() for f in ("src/assist/scene.py", "src/assist/camera.py",
                                                                  "assets/wheelchair_piper_lite.xml"))
                      + mujoco.__version__.encode()).hexdigest()[:12]
cache = Path(tempfile.gettempdir()) / f"kwvip_frames_{_key}.pkl"
if cache.exists():
    frames = pickle.loads(cache.read_bytes())
else:
    frames = []; sc = None; key = None
    for tr in official_trials()[:20] + supplementary_trials():
        if tr.layout_str != key:
            if sc: sc.close()
            sc = Scene(layout=tr.layout); key = tr.layout_str
        sc.reset(tr.dpos, tr.yaw_deg, tr.light)
        frames.append((capture(sc.renderer, sc.model, sc.data), sc.floors))
    sc.close(); cache.write_bytes(pickle.dumps(frames))
T = {f: P.make_templates(f) for f in {fl for _, fl in frames}}
def head_v2(fr, tm):
    if hasattr(P, "blue_mask"):
        b = P.blue_mask(fr)
        d = P.detect_v2(fr, tm, blue=b)
        return d, (P.blue_blobs(fr, d[0]["normal"], d[0]["center"], blue=b) if d else [])
    d = P.detect_v2(fr, tm)
    return d, (P.blue_blobs(fr, d[0]["normal"], d[0]["center"]) if d else [])
out = {}
for name, fn in (("v1 detect", lambda fr, tm: (P.detect(fr, tm), [])), ("v2 head (detect_v2+blue_blobs)", head_v2)):
    best = []
    for rep in range(3):
        t0 = time.perf_counter(); res = [fn(fr, T[fl]) for fr, fl in frames]; best.append((time.perf_counter() - t0) / len(frames) * 1000)
    out[name] = [([(r["floor"], np.round(r["center"], 9).tolist(), round(r["score"], 9), round(r["margin"], 9)) for r in d], [np.round(b, 9).tolist() for b in bl]) for d, bl in res]
    print(f"{name}: {min(best):.1f} ms/장면 (3회 중 최소, {len(frames)}장면)")
tag = sys.argv[1]
(Path(tempfile.gettempdir()) / f"kwvip_percep_{tag}.pkl").write_bytes(pickle.dumps(out))

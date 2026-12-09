# 사유 코드 분포 (v2 작업 4)

`experiments/v2/label_reasons.py`가 만든 표. 행동·층은 v1 규칙 그대로이고(dev·holdout은 커밋된 결과와 같음을 확인), 사유 이름만 붙였다. 사유 정의: `src/assist/reasons.py`.

| 집합 | ok | wait | forbidden | not_in_scene | multi_target | ambiguous | not_command | out_of_scope |
|---|---|---|---|---|---|---|---|---|
| dev (78) | 28 | 7 | 17 | 5 | 1 | 6 | 10 | 4 |
| holdout (30) | 12 | 3 | 5 | 3 | 0 | 3 | 1 | 3 |
| checks (5) | 2 | 0 | 2 | 1 | 0 | 0 | 0 | 0 |
| adv_dev (33) | 11 | 1 | 6 | 0 | 1 | 3 | 10 | 1 |

- 행동이 기대와 다른 문장의 사유는 `nlu_reasons.csv`에서 `action`과 `expected_action`을 비교해 본다.

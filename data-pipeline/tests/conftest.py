"""파이프라인 단위 테스트의 경로 설정.

스크립트들은 `sys.path.insert(0, <data-pipeline>)` 로 `common`·`config` 를 찾는다. 테스트도 같은
자리를 보게 해 둔다. DB·LLM 은 부르지 않는다 — 여기 테스트는 순수 함수만 다룬다.
돌리는 법: `cd data-pipeline && python -m pytest tests` (pytest 는 requirements 에 없다. CI 가 따로 깐다).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _krx_outage_state_stays_in_one_test(monkeypatch):
    """KRX '답 없음' 표시(common/krx_client.py)가 테스트 사이로 새지 않게 한다.

    표시는 프로세스 변수와 러너 임시 폴더의 파일에 남는다. pytest 는 한 프로세스이고 CI 러너에는 RUNNER_TEMP 가 있어,
    재시도를 다 쓰는 테스트 하나가 뒤 테스트의 krx_get 을 '짧게 떠보기'로 바꿔 버린다. 파일을 보는 테스트는 `_state_path` 를
    스스로 다시 건다(tests/test_krx_outage.py).
    """
    import common.krx_client as krx

    monkeypatch.setattr(krx, "_down_at", None)
    monkeypatch.setattr(krx, "_missed_at", None)
    monkeypatch.setattr(krx, "_state_path", lambda: None)

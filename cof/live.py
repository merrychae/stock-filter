"""장중 30분 자동 분석: 한 번 실행되면 장이 끝날 때까지 30분마다(정각·30분) 분석하고 결과를 바로 저장한다.

GitHub 예약 실행은 자주 늦거나 빠지기 때문에, 아침에 한 번만 떠도 하루 종일 돌도록 실행 안에서 반복한다.
"""
import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta

from . import data
from . import run as R
from .data import KST, log

START, END = (9, 0), (15, 40)      # 분석 시간대 (한국시간)
MAX_SEC = 5 * 3600 + 30 * 60       # 한 실행은 최대 5시간 30분 (GitHub 한도 6시간) → 남은 시간은 다음 예약 실행이 이어받음


def now():
    return datetime.now(KST)


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True)


def publish(label):
    """docs/data 결과를 바로 커밋·푸시 (다른 실행과 겹치면 최신 상태 위에 다시 얹어서 재시도)."""
    git("config", "user.name", "stock-filter-bot")
    git("config", "user.email", "bot@users.noreply.github.com")
    for attempt in range(4):
        git("add", "docs/data")
        if git("diff", "--cached", "--quiet").returncode == 0:
            return True
        git("commit", "-m", f"data: 장중 {label} 분석 결과")
        if git("push").returncode == 0:
            log("live", f"{label} 결과 저장")
            return True
        keep = tempfile.mkdtemp()
        shutil.copytree(R.OUT, os.path.join(keep, "data"))
        git("fetch", "origin", "main")
        git("reset", "--hard", "origin/main")
        shutil.rmtree(R.OUT, ignore_errors=True)
        shutil.copytree(os.path.join(keep, "data"), R.OUT)
        time.sleep(5)
    log("live", f"{label} 저장 실패")
    return False


def next_slot(t):
    """다음 정각 또는 30분."""
    base = t.replace(second=0, microsecond=0)
    m = 30 if base.minute < 30 else 60
    return base.replace(minute=0) + timedelta(minutes=m)


def main():
    t0 = time.time()
    t = now()
    if t.weekday() >= 5 or (t.hour, t.minute) >= END:
        log("live", "장 시간이 아님 → 종료")
        return
    start = t.replace(hour=START[0], minute=START[1], second=0, microsecond=0)
    if t < start:
        log("live", f"{start:%H:%M}까지 대기")
        time.sleep((start - t).total_seconds())
    # 개장 후 한동안은 거래소가 오늘 시세를 아직 공개하지 않아 '오늘'이 안 잡힌다 → 12시까지 2분 간격으로 다시 확인
    while data.latest_business_day() != now().strftime("%Y%m%d"):
        if now().hour >= 12:
            log("live", "12시까지 오늘 시세가 안 잡힘 (휴장일로 보고) → 종료")
            return
        log("live", "오늘 시세가 아직 안 잡힘 → 2분 뒤 다시 확인")
        time.sleep(120)
    log("live", f"오늘 시세 확인 ({now():%H:%M})")

    while True:
        t = now()
        if (t.hour, t.minute) >= END:
            break
        if time.time() - t0 > MAX_SEC:
            log("live", "실행 시간 한도 → 다음 예약 실행이 이어받음")
            break
        try:
            R.main()
            publish(now().strftime("%H:%M"))
        except Exception as e:
            log("live", f"분석 실패: {e}")
        nxt = next_slot(now())
        if (nxt.hour, nxt.minute) >= END or time.time() - t0 + (nxt - now()).total_seconds() > MAX_SEC:
            break
        log("live", f"다음 분석 {nxt:%H:%M}")
        time.sleep(max(0, (nxt - now()).total_seconds()))
    log("live", "장중 자동 분석 종료")


if __name__ == "__main__":
    main()

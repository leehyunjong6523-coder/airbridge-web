#!/usr/bin/env python3
"""DHL / FedEx / UPS 유류할증료를 각 사 페이지에서 읽어 fuel.json 을 갱신한다.

- 매주 월요일(한국시간) GitHub Actions 에서 실행된다.
- 이번 주 월요일 날짜와 일치하는 행만 사용한다.
- 세 곳 중 하나라도 못 읽거나, 값이 이상하면 fuel.json 을 건드리지 않고 실패(exit 1)한다.
  (일부만 바꾸면 사이트에 "이번 주 기준"이라고 표시되면서 값이 섞이기 때문)
- 수동 실행 시 TARGET_DATE=YYYY-MM-DD 로 기준 주를 지정할 수 있다.
"""
import datetime as dt
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FUEL = ROOT / "fuel.json"
DEBUG = ROOT / "debug"
KST = dt.timezone(dt.timedelta(hours=9))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")

URLS = {
    "dhl": "https://mydhl.express.dhl/kr/ko/ship/surcharges.html#/fuel_surcharge",
    "fedex": "https://www.fedex.com/ko-kr/shipping/surcharges.html",
    "ups": "https://www.ups.com/kr/ko/support/shipping-support/shipping-costs-rates/fuel-surcharges",
}

PCT = r"(\d{1,3}(?:\.\d+)?)\s*%"

# DHL: "11월 23-29, 2026 49.25%" / "11월 30일~12월 6일, 2026 48.00%"
DHL_ROW = re.compile(
    r"(\d{1,2})\s*월\s*(\d{1,2})\s*일?\s*[-~–]\s*(?:(\d{1,2})\s*월\s*)?(\d{1,2})\s*일?\s*,?\s*(\d{4})"
    r"(?:.{0,40}?)" + PCT, re.S)
# FedEx: "30 11월, 2026 - 06 12월, 2026 $3.708 45.75%"
FEDEX_ROW = re.compile(
    r"(\d{1,2})\s*(\d{1,2})\s*월\s*,?\s*(\d{4})\s*[-–~]\s*(\d{1,2})\s*(\d{1,2})\s*월\s*,?\s*(\d{4})"
    r"(?:.{0,60}?)" + PCT, re.S)
# UPS: "2026/11/30 46.50%"
UPS_ROW = re.compile(r"(\d{4})/(\d{2})/(\d{2})\s*" + PCT)


def parse_dhl(text):
    rows = []
    for m in DHL_ROW.finditer(text):
        m1, d1, m2, d2, year, pct = m.groups()
        m1, d1, year = int(m1), int(d1), int(year)
        end_month = int(m2) if m2 else m1
        start_year = year - 1 if end_month < m1 else year
        try:
            rows.append((dt.date(start_year, m1, d1), float(pct)))
        except ValueError:
            continue
    return rows


def parse_fedex(text):
    rows = []
    for m in FEDEX_ROW.finditer(text):
        d1, m1, y1, _d2, _m2, _y2, pct = m.groups()
        try:
            rows.append((dt.date(int(y1), int(m1), int(d1)), float(pct)))
        except ValueError:
            continue
    return rows


def parse_ups(text):
    rows = []
    for m in UPS_ROW.finditer(text):
        y, mo, d, pct = m.groups()
        try:
            rows.append((dt.date(int(y), int(mo), int(d)), float(pct)))
        except ValueError:
            continue
    return rows


PARSERS = {"dhl": parse_dhl, "fedex": parse_fedex, "ups": parse_ups}


def pick(rows, target, name):
    """target(월요일)과 시작일이 같은 행의 값을 돌려준다. 못 찾으면 ValueError, 값이 엇갈리면 RuntimeError."""
    vals = sorted({pct for start, pct in rows if start == target})
    if not vals:
        found = sorted({str(s) for s, _ in rows})
        raise ValueError(f"{target} 시작 주 행을 못 찾음 (찾은 시작일: {found or '없음'})")
    if len(vals) > 1:
        raise RuntimeError(f"{name}: {target} 주 값이 여러 개로 엇갈림 {vals}")
    return vals[0]


def target_monday():
    env = os.environ.get("TARGET_DATE", "").strip()
    d = dt.date.fromisoformat(env) if env else dt.datetime.now(KST).date()
    return d - dt.timedelta(days=d.weekday())


def page_text(page):
    parts = []
    for fr in page.frames:
        try:
            parts.append(fr.locator("body").inner_text(timeout=3000))
        except Exception:
            pass
    return "\n".join(parts).replace("\xa0", " ")


def diag_fetch(page, name):
    """페이지 이동이 실패했을 때, 서버가 실제로 뭘 돌려주는지 로그에 남긴다."""
    try:
        r = page.context.request.get(URLS[name].split("#")[0], timeout=30000)
        print(f"[진단:{name}] 직접요청 status={r.status} content-type={r.headers.get('content-type')} "
              f"content-disposition={r.headers.get('content-disposition')} server={r.headers.get('server')}")
        print(f"[진단:{name}] 본문 앞부분: {r.body()[:400]!r}")
    except Exception as e:
        print(f"[진단:{name}] 직접요청도 실패: {e}")


def read_carrier(page, name, target, timeout=60):
    DEBUG.mkdir(exist_ok=True)
    nav = {}

    def on_resp(resp):
        try:
            if resp.request.is_navigation_request() and resp.frame == page.main_frame:
                nav["status"] = resp.status
                nav["ctype"] = resp.headers.get("content-type")
        except Exception:
            pass

    page.on("response", on_resp)
    deadline = time.time() + timeout
    last_err, text = None, ""
    try:
        try:
            page.goto(URLS[name], wait_until="domcontentloaded", timeout=60000)
        except Exception as e:
            diag_fetch(page, name)
            raise ValueError(f"접속 실패: {str(e).splitlines()[0]}")
        while time.time() < deadline:
            page.wait_for_timeout(2000)
            text = page_text(page)
            try:
                return pick(PARSERS[name](text), target, name)
            except ValueError as e:
                last_err = e
        raise ValueError(str(last_err))
    finally:
        (DEBUG / f"{name}.txt").write_text(text, encoding="utf-8")
        flat = re.sub(r"\s+", " ", text)
        print(f"[진단:{name}] nav={nav} 글자수={len(flat)}")
        print(f"[진단:{name}] 텍스트 앞부분: {flat[:500]}")
        print(f"[진단:{name}] '%' 주변: {re.findall(r'.{0,25}%', flat)[:6]}")
        try:
            page.screenshot(path=str(DEBUG / f"{name}.png"), full_page=True)
        except Exception:
            pass


def main():
    from playwright.sync_api import sync_playwright  # 파서 시험 때 playwright 없이도 import 되도록 지연 import

    target = target_monday()
    end = target + dt.timedelta(days=6)
    prev = json.loads(FUEL.read_text(encoding="utf-8"))
    print(f"기준 주: {target} ~ {end}")

    results, errors = {}, []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        ctx = browser.new_context(locale="ko-KR", timezone_id="Asia/Seoul",
                                  user_agent=UA, viewport={"width": 1400, "height": 1000})
        for name in URLS:
            page = ctx.new_page()
            try:
                results[name] = read_carrier(page, name, target)
                print(f"{name}: {results[name]:.2f}%")
            except Exception as e:
                errors.append(f"{name}: {e}")
            finally:
                page.close()
        browser.close()

    for name, v in results.items():
        if not (10 <= v <= 80):
            errors.append(f"{name}: 값 {v}% 가 정상 범위(10~80%) 밖")
        elif abs(v - float(prev[name])) > 15:
            errors.append(f"{name}: 지난주({prev[name]}%) 대비 변동이 너무 큼 ({v}%)")

    if errors:
        print("\n[실패] fuel.json 은 바꾸지 않았습니다.")
        for e in errors:
            print(" -", e)
        sys.exit(1)

    date_str = f"{target} ~ {end}"
    unchanged = (all(float(prev[k]) == results[k] for k in URLS) and prev.get("date") == date_str)
    if unchanged:
        print("변경 없음 (이미 최신)")
        return

    FUEL.write_text(
        '{\n  "dhl":   %.2f,\n  "fedex": %.2f,\n  "ups":   %.2f,\n  "date":  "%s"\n}\n'
        % (results["dhl"], results["fedex"], results["ups"], date_str),
        encoding="utf-8",
    )
    print("fuel.json 갱신 완료")


if __name__ == "__main__":
    main()

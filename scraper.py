#!/usr/bin/env python3
"""
長庚醫療財團法人北區院區（基隆、台北、長庚診所、林口、桃園、土城）
風免科、皮膚科與美容醫學中心（皮膚科自費診）門診即時爬蟲

資料來源：長庚醫療財團法人網路掛號系統 (https://register.cgmh.org.tw/)
輸出檔案：data/schedule.json
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests
import urllib3
from bs4 import BeautifulSoup

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "schedule.json"

TARGETS: list[dict[str, Any]] = [
    # 風免科
    {
        "dept": "風免科",
        "branch": "基隆長庚",
        "branch_code": "2",
        "label": "基隆長庚 風免科",
        "url": "https://register.cgmh.org.tw/Department/2/21800C",
    },
    {
        "dept": "風免科",
        "branch": "台北長庚",
        "branch_code": "1",
        "label": "台北長庚 風免科",
        "url": "https://register.cgmh.org.tw/Department/1/11800A",
    },
    {
        "dept": "風免科",
        "branch": "林口長庚",
        "branch_code": "3",
        "label": "林口長庚 風免科",
        "url": "https://register.cgmh.org.tw/Department/3/31800A",
    },
    {
        "dept": "風免科",
        "branch": "桃園長庚",
        "branch_code": "5",
        "label": "桃園長庚 風免科",
        "url": "https://register.cgmh.org.tw/Department/5/51800A53V10B",
    },
    {
        "dept": "風免科",
        "branch": "土城醫院",
        "branch_code": "V",
        "label": "土城醫院 風免科",
        "url": "https://register.cgmh.org.tw/Department/V/V1800A",
    },
    # 皮膚科（一般健保門診）
    {
        "dept": "皮膚科",
        "branch": "基隆長庚",
        "branch_code": "2",
        "label": "基隆長庚 皮膚科",
        "url": "https://register.cgmh.org.tw/Department/2/23800A",
    },
    {
        "dept": "皮膚科",
        "branch": "台北長庚",
        "branch_code": "1",
        "label": "台北長庚 皮膚科",
        "url": "https://register.cgmh.org.tw/Department/1/13800A138A0A138B0A",
    },
    {
        "dept": "皮膚科",
        "branch": "林口長庚",
        "branch_code": "3",
        "label": "林口長庚 皮膚科",
        "url": "https://register.cgmh.org.tw/Department/3/33800A338A0A338B0A",
    },
    {
        "dept": "皮膚科",
        "branch": "桃園長庚",
        "branch_code": "5",
        "label": "桃園長庚 皮膚科",
        "url": "https://register.cgmh.org.tw/Department/5/53800A",
    },
    {
        "dept": "皮膚科",
        "branch": "土城醫院",
        "branch_code": "V",
        "label": "土城醫院 皮膚科",
        "url": "https://register.cgmh.org.tw/Department/V/V3800A",
    },
    # 皮膚科（美容醫學中心／自費門診，自動過濾僅保留皮膚科醫師）
    {
        "dept": "皮膚科",
        "branch": "桃園長庚",
        "branch_code": "5",
        "label": "桃園長庚 美容醫學中心（皮膚科）",
        "url": "https://register.cgmh.org.tw/Department/5/52L51A52L53A52L54A52L55A52L5DA52L80A52L00A52L00B",
        "filter_specialty": "皮膚科",
        "extra_notes": ["美醫", "自費"],
    },
    {
        "dept": "皮膚科",
        "branch": "長庚診所",
        "branch_code": "B",
        "label": "長庚診所 美容醫學門診（皮膚科）",
        "url": "https://register.cgmh.org.tw/Department/B/B2100AB2200A",
        "filter_specialty": "皮膚科",
        "extra_notes": ["美醫", "自費"],
    },
]

BASE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
}

DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})\s*[（(]([一二三四五六日])[）)]")
# 長庚診別代碼通常為 5 碼英數（首碼 1=上午, 2=下午, 3=晚間），後接空白與中文醫師姓名
ENTRY_SPLIT_RE = re.compile(r"(?=[123][0-9A-Za-z]{4}\s+[\u4e00-\u9fff])")
ENTRY_CODE_RE = re.compile(r"^([123][0-9A-Za-z]{4})\s+(.+)$")
SUB_DOCTOR_RE = re.compile(
    r"[（(]([\u4e00-\u9fff]{2,5})[）)]\s*[（(]代[診]?[）)]"
)
OPTION_DOCTOR_RE = re.compile(r"^([\u4e00-\u9fff]{2,5})\s*[（(]([^）)]+)[）)]")

# 這些字串常直接緊貼在醫師姓名後方（無空白），需在萃取姓名之前先拆離
SUFFIX_TOKENS = [
    "皮膚科，自費診",
    "皮膚科,自費診",
    "整形外科，自費診",
    "整形外科,自費診",
    "整型外科，自費診",
    "整型外科,自費診",
    "美容中心皮膚科",
    "皮膚科",
    "整形外科",
    "整型外科",
    "自費診",
    "超過掛號開放時間",
    "未開放掛號",
    "科初診可掛",
    "初診可掛",
    "科初診",
    "初診",
    "現場掛號",
    "網路額滿",
]

SESSION_ALIASES = {
    "上午": "上午",
    "下午": "下午",
    "晚間": "晚間",
    "夜診": "晚間",
}

WEEKDAY_NAMES = ["一", "二", "三", "四", "五", "六", "日"]


def resolve_date(month: int, day: int, ref_today: date) -> date:
    """將無年份的 MM/DD 轉為正確西元日期，處理跨年（12 月 → 1 月）情境。"""
    year = ref_today.year
    try:
        candidate = date(year, month, day)
    except ValueError:
        candidate = date(year + 1, month, day)

    if candidate < ref_today - timedelta(days=14):
        return date(year + 1, month, day)
    if candidate > ref_today + timedelta(days=300):
        return date(year - 1, month, day)
    return candidate


def extract_specialty_doctors(soup: BeautifulSoup, specialty: str) -> set[str]:
    """
    從長庚美容醫學頁面的醫師下拉選單 (<option>) 萃取指定科別醫師姓名清單，
    例如「紀敏慧(美容中心皮膚科)」或「顏如劭(皮膚科)」。
    """
    allowed: set[str] = set()
    for opt in soup.find_all("option"):
        text = re.sub(r"\s+", "", opt.get_text(strip=True))
        m = OPTION_DOCTOR_RE.match(text)
        if m and specialty in m.group(2):
            allowed.add(m.group(1))
    return allowed


def parse_doctor_entry(raw_entry: str) -> dict[str, Any] | None:
    """解析單筆醫師門診字串，區分 open / cancelled / substitute 狀態並辨識科別標籤。"""
    text = re.sub(r"\s+", " ", raw_entry).strip()
    if not text:
        return None

    m = ENTRY_CODE_RE.match(text)
    if not m:
        return None

    clinic_code, tail = m.group(1), m.group(2).strip()

    # 先從原始字串偵測是否明示科別（用於美容醫學中心區分皮膚科 vs 整形外科）
    entry_specialty: str | None = None
    if "皮膚科" in tail:
        entry_specialty = "皮膚科"
    elif "整形外科" in tail or "整型外科" in tail:
        entry_specialty = "整形外科"

    notes: list[str] = []
    if "超過掛號開放時間" in tail:
        notes.append("超過掛號開放時間")
    if "未開放掛號" in tail:
        notes.append("未開放掛號")
    if "額滿" in tail:
        notes.append("額滿")
    if "無視訊" in tail:
        notes.append("無視訊")
    if "自費" in tail:
        notes.append("自費")

    # 保護醫師姓名不被緊貼的科別／狀態詞吃進去，在這些詞前插入分隔空白
    cleaned = tail
    for token in SUFFIX_TOKENS:
        if token in cleaned:
            cleaned = cleaned.replace(token, f" {token} ")

    # 萃取開頭 2~5 字中文姓名（停在空白或括號前）
    name_match = re.match(r"^([\u4e00-\u9fff]{2,5})(.*)$", cleaned.strip())
    if not name_match:
        return None

    doctor_name = name_match.group(1)
    rest = name_match.group(2).strip()

    status = "open"
    substitute: str | None = None

    sub_match = SUB_DOCTOR_RE.search(rest)
    if sub_match:
        status = "substitute"
        substitute = sub_match.group(1)
    elif re.search(r"[（(]代[診]?[）)]", rest):
        status = "substitute"
    elif "停診" in rest or "請假" in rest:
        status = "cancelled"

    dedup_notes = list(dict.fromkeys(notes))

    return {
        "code": clinic_code,
        "doctor": doctor_name,
        "status": status,
        "substitute": substitute,
        "notes": dedup_notes,
        "entry_specialty": entry_specialty,
    }


def parse_cell_doctors(cell) -> list[dict[str, Any]]:
    """從單一時段儲存格解析所有醫師名單。"""
    raw_text = cell.get_text(" ", strip=True)
    raw_text = re.sub(r"\s+", " ", raw_text).strip()
    if not raw_text:
        return []

    chunks = [c.strip() for c in ENTRY_SPLIT_RE.split(raw_text) if c.strip()]
    doctors: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for chunk in chunks:
        parsed = parse_doctor_entry(chunk)
        if not parsed:
            continue
        key = (parsed["code"], parsed["doctor"])
        if key not in seen:
            seen.add(key)
            doctors.append(parsed)
    return doctors


def find_schedule_table(soup: BeautifulSoup):
    """找到包含『日期』與門診時段表頭的 <table>，容許表頭位於前 3 列。"""
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        for row_idx, tr in enumerate(rows[:3]):
            headers = [
                cell.get_text(" ", strip=True)
                for cell in tr.find_all(["th", "td"])
            ]
            joined = " ".join(headers)
            if "日期" in joined and any(k in joined for k in SESSION_ALIASES):
                return table, headers, row_idx
    return None, [], -1


def summarize_html_for_debug(html: str, resp: requests.Response) -> str:
    """萃取實際回傳頁面的診斷摘要，方便從 GitHub Actions 或 schedule.json 除錯。"""
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    table_count = len(soup.find_all("table"))
    body_text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
    snippet = body_text[:180]
    return (
        f"HTTP {resp.status_code} | final_url={resp.url} | enc={resp.encoding} "
        f"| len={len(html)} | tables={table_count} | title={title!r} | snippet={snippet!r}"
    )


def parse_department_html(
    html: str,
    target: dict[str, Any],
    ref_today: date,
    resp: requests.Response | None = None,
) -> list[dict[str, Any]]:
    """解析單一長庚科別門診頁面 HTML，回傳標準化門診紀錄清單。"""
    soup = BeautifulSoup(html, "html.parser")
    table, headers, header_row_idx = find_schedule_table(soup)
    if table is None:
        debug = f" ({summarize_html_for_debug(html, resp)})" if resp is not None else ""
        raise ValueError(f"找不到門診表格：{target.get('label', target['branch'])}{debug}")

    col_map: dict[int, str] = {}
    for idx, header_text in enumerate(headers):
        for alias, canonical in SESSION_ALIASES.items():
            if alias in header_text:
                col_map[idx] = canonical
                break

    if not col_map:
        raise ValueError(f"無法辨識時段欄位：{headers}")

    filter_specialty: str | None = target.get("filter_specialty")
    allowed_doctors: set[str] = set()
    if filter_specialty:
        allowed_doctors = extract_specialty_doctors(soup, filter_specialty)
        logger.info(
            "%s 從醫師選單辨識出 %d 位 %s 醫師",
            target.get("label", target["branch"]),
            len(allowed_doctors),
            filter_specialty,
        )

    extra_notes: list[str] = list(target.get("extra_notes") or [])

    records: list[dict[str, Any]] = []
    rows = table.find_all("tr")[header_row_idx + 1 :]
    for row in rows:
        cells = row.find_all(["td", "th"])
        if not cells:
            continue
        date_text = cells[0].get_text(" ", strip=True)
        m = DATE_RE.search(date_text)
        if not m:
            continue

        month, day = int(m.group(1)), int(m.group(2))
        resolved = resolve_date(month, day, ref_today)
        weekday = WEEKDAY_NAMES[resolved.weekday()]

        for col_idx, session_name in col_map.items():
            if col_idx >= len(cells):
                continue
            doctors = parse_cell_doctors(cells[col_idx])
            for doc in doctors:
                # 美容醫學中心頁面會混排整形外科與皮膚科，僅保留指定科別醫師
                if filter_specialty:
                    spec = doc["entry_specialty"]
                    if spec is not None and spec != filter_specialty:
                        continue
                    if spec is None and allowed_doctors and doc["doctor"] not in allowed_doctors:
                        continue
                    if spec is None and not allowed_doctors:
                        continue

                merged_notes = list(dict.fromkeys([*extra_notes, *doc["notes"]]))
                records.append(
                    {
                        "date": resolved.isoformat(),
                        "weekday": weekday,
                        "dept": target["dept"],
                        "branch": target["branch"],
                        "session": session_name,
                        "code": doc["code"],
                        "doctor": doc["doctor"],
                        "status": doc["status"],
                        "substitute": doc["substitute"],
                        "notes": merged_notes,
                        "source_url": target["url"],
                    }
                )
    return records


def decode_response_text(resp: requests.Response) -> str:
    """優先尊重伺服器宣告的 UTF-8 編碼，避免 apparent_encoding 誤判造成中文亂碼。"""
    ct = (resp.headers.get("Content-Type") or "").lower()
    if "utf-8" in ct or "utf8" in ct:
        resp.encoding = "utf-8"
    elif not resp.encoding or resp.encoding.lower() in ("iso-8859-1", "latin-1"):
        resp.encoding = resp.apparent_encoding or "utf-8"
    return resp.text


def fetch_response(
    session: requests.Session,
    url: str,
    headers: dict[str, str],
    retries: int = 3,
) -> requests.Response:
    """抓取長庚頁面，自動處理台灣政府/醫院憑證鏈異常與網路重試。"""
    last_err: Exception | None = None
    verify_ssl = True

    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, headers=headers, timeout=25, verify=verify_ssl)
            resp.raise_for_status()
            return resp
        except requests.exceptions.SSLError as err:
            logger.warning("SSL 憑證驗證失敗（%s），改用 verify=False 重試", url)
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            verify_ssl = False
            last_err = err
        except requests.RequestException as err:
            last_err = err
            logger.warning("抓取失敗 (%d/%d) %s: %s", attempt, retries, url, err)
            time.sleep(2 * attempt)

    raise RuntimeError(f"無法抓取 {url}: {last_err}") from last_err


def fetch_and_parse_target(
    target: dict[str, Any],
    ref_today: date,
) -> list[dict[str, Any]]:
    """
    對單一目標依序嘗試多種抓取策略（皆使用獨立 Session 避免跨院區 Cookie 干擾），
    解決「HTTP 200 但找不到門診表格」時不重試的問題。
    """
    label = target.get("label", f"{target['branch']} {target['dept']}")
    branch_home = f"https://register.cgmh.org.tw/Register/{target['branch_code']}"
    strategies = [
        ("獨立Session直連", False, {**BASE_HEADERS, "Referer": branch_home}),
        ("先訪院區首頁再抓科別", True, {**BASE_HEADERS, "Referer": branch_home}),
        (
            "無Referer乾淨標頭重試",
            False,
            {
                "User-Agent": BASE_HEADERS["User-Agent"],
                "Accept": BASE_HEADERS["Accept"],
                "Accept-Language": "zh-TW,zh;q=0.9",
            },
        ),
    ]

    last_exc: Exception | None = None
    for idx, (strategy_name, warm_home, req_headers) in enumerate(strategies, start=1):
        session = requests.Session()
        try:
            if warm_home:
                try:
                    fetch_response(session, branch_home, req_headers, retries=1)
                    time.sleep(0.5)
                except Exception as warm_err:
                    logger.warning("預先訪問 %s 失敗（忽略並繼續）：%s", branch_home, warm_err)

            resp = fetch_response(session, target["url"], req_headers, retries=2)
            html = decode_response_text(resp)
            parsed = parse_department_html(html, target, ref_today, resp=resp)
            if parsed:
                if idx > 1:
                    logger.info(
                        "%s 於第 %d 策略（%s）成功：%d 筆",
                        label,
                        idx,
                        strategy_name,
                        len(parsed),
                    )
                return parsed
            raise ValueError(
                f"門診表格解析為 0 筆：{label} ({summarize_html_for_debug(html, resp)})"
            )
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "%s 第 %d 策略（%s）失敗：%s",
                label,
                idx,
                strategy_name,
                exc,
            )
            time.sleep(1.5 * idx)

    assert last_exc is not None
    raise last_exc


def load_existing_data(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def main() -> None:
    now_tw = datetime.now(TAIPEI_TZ)
    today_tw = now_tw.date()
    existing = load_existing_data(OUTPUT_PATH)
    existing_records = existing.get("records", [])

    all_records: list[dict[str, Any]] = []
    source_statuses: list[dict[str, Any]] = []

    for target in TARGETS:
        label = target.get("label", f"{target['branch']} {target['dept']}")
        try:
            parsed = fetch_and_parse_target(target, today_tw)
            all_records.extend(parsed)
            source_statuses.append(
                {
                    "label": label,
                    "dept": target["dept"],
                    "branch": target["branch"],
                    "url": target["url"],
                    "ok": True,
                    "count": len(parsed),
                }
            )
            logger.info("完成 %s：%d 筆門診", label, len(parsed))
        except Exception as exc:
            logger.error("抓取 %s 失敗：%s（保留舊資料）", label, exc)
            fallback = [
                r
                for r in existing_records
                if r.get("source_url") == target["url"]
                and r.get("date", "") >= today_tw.isoformat()
            ]
            all_records.extend(fallback)
            source_statuses.append(
                {
                    "label": label,
                    "dept": target["dept"],
                    "branch": target["branch"],
                    "url": target["url"],
                    "ok": False,
                    "count": len(fallback),
                    "error": str(exc),
                }
            )
        time.sleep(0.5)

    branch_order = {
        "基隆長庚": 1,
        "台北長庚": 2,
        "長庚診所": 3,
        "林口長庚": 4,
        "桃園長庚": 5,
        "土城醫院": 6,
    }
    session_order = {"上午": 1, "下午": 2, "晚間": 3}
    all_records.sort(
        key=lambda r: (
            r["date"],
            branch_order.get(r["branch"], 99),
            session_order.get(r["session"], 99),
            r["doctor"],
            r["code"],
        )
    )

    payload = {
        "meta": {
            "updated_at": now_tw.isoformat(timespec="seconds"),
            "updated_display": now_tw.strftime("%Y/%m/%d %H:%M"),
            "timezone": "Asia/Taipei",
            "total_records": len(all_records),
            "departments": ["風免科", "皮膚科"],
            "branches": ["基隆長庚", "台北長庚", "長庚診所", "林口長庚", "桃園長庚", "土城醫院"],
            "sources": source_statuses,
        },
        "records": all_records,
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("已寫入 %s（共 %d 筆）", OUTPUT_PATH, len(all_records))


if __name__ == "__main__":
    main()

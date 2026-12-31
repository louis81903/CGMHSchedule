#!/usr/bin/env python3
"""
長庚醫療財團法人北區 5 院區（基隆、台北、林口、桃園、土城）
風免科與皮膚科門診即時爬蟲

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

TARGETS: list[dict[str, str]] = [
    # 風免科
    {
        "dept": "風免科",
        "branch": "基隆長庚",
        "branch_code": "2",
        "url": "https://register.cgmh.org.tw/Department/2/21800C",
    },
    {
        "dept": "風免科",
        "branch": "台北長庚",
        "branch_code": "1",
        "url": "https://register.cgmh.org.tw/Department/1/11800A",
    },
    {
        "dept": "風免科",
        "branch": "林口長庚",
        "branch_code": "3",
        "url": "https://register.cgmh.org.tw/Department/3/31800A",
    },
    {
        "dept": "風免科",
        "branch": "桃園長庚",
        "branch_code": "5",
        "url": "https://register.cgmh.org.tw/Department/5/51800A53V10B",
    },
    {
        "dept": "風免科",
        "branch": "土城醫院",
        "branch_code": "V",
        "url": "https://register.cgmh.org.tw/Department/V/V1800A",
    },
    # 皮膚科
    {
        "dept": "皮膚科",
        "branch": "基隆長庚",
        "branch_code": "2",
        "url": "https://register.cgmh.org.tw/Department/2/23800A",
    },
    {
        "dept": "皮膚科",
        "branch": "台北長庚",
        "branch_code": "1",
        "url": "https://register.cgmh.org.tw/Department/1/13800A138A0A138B0A",
    },
    {
        "dept": "皮膚科",
        "branch": "林口長庚",
        "branch_code": "3",
        "url": "https://register.cgmh.org.tw/Department/3/33800A338A0A338B0A",
    },
    {
        "dept": "皮膚科",
        "branch": "桃園長庚",
        "branch_code": "5",
        "url": "https://register.cgmh.org.tw/Department/5/53800A",
    },
    {
        "dept": "皮膚科",
        "branch": "土城醫院",
        "branch_code": "V",
        "url": "https://register.cgmh.org.tw/Department/V/V3800A",
    },
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})\s*[（(]([一二三四五六日])[）)]")
# 長庚診別代碼通常為 5 碼英數（首碼 1=上午, 2=下午, 3=晚間），後接空白與中文醫師姓名
ENTRY_SPLIT_RE = re.compile(r"(?=[123][0-9A-Za-z]{4}\s+[\u4e00-\u9fff])")
ENTRY_HEAD_RE = re.compile(r"^([123][0-9A-Za-z]{4})\s+([\u4e00-\u9fff]{2,5})(.*)$")
SUB_DOCTOR_RE = re.compile(
    r"[（(]([\u4e00-\u9fff]{2,5})[）)]\s*[（(]代[診]?[）)]"
)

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
        # 處理閏年 2/29 跨年邊界
        candidate = date(year + 1, month, day)

    if candidate < ref_today - timedelta(days=14):
        return date(year + 1, month, day)
    if candidate > ref_today + timedelta(days=300):
        return date(year - 1, month, day)
    return candidate


def parse_doctor_entry(raw_entry: str) -> dict[str, Any] | None:
    """解析單筆醫師門診字串，區分 open / cancelled / substitute 狀態。"""
    text = re.sub(r"\s+", " ", raw_entry).strip()
    if not text:
        return None

    m = ENTRY_HEAD_RE.match(text)
    if not m:
        return None

    clinic_code, doctor_name, rest = m.group(1), m.group(2), m.group(3).strip()

    # 若醫師姓名被後方的狀態詞黏在一起（例如：楊曜嘉超過掛號開放時間）
    trailing_phrases = [
        "超過掛號開放時間",
        "未開放掛號",
        "科初診可掛",
        "初診可掛",
        "現場掛號",
        "網路額滿",
    ]
    notes: list[str] = []
    combined = doctor_name + rest
    for phrase in trailing_phrases:
        if phrase in combined:
            if phrase in ("超過掛號開放時間", "未開放掛號"):
                notes.append(phrase)
            combined = combined.replace(phrase, " ")

    # 重新分離醫師姓名與括號備註
    name_match = re.match(r"^([\u4e00-\u9fff]{2,5})(.*)$", combined.strip())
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

    if "額滿" in rest:
        notes.append("額滿")
    if "無視訊" in rest:
        notes.append("無視訊")
    if "自費" in rest:
        notes.append("自費")

    # 去除重複備註並保持順序
    dedup_notes = list(dict.fromkeys(notes))

    return {
        "code": clinic_code,
        "doctor": doctor_name,
        "status": status,  # "open" | "cancelled" | "substitute"
        "substitute": substitute,
        "notes": dedup_notes,
    }


def parse_cell_doctors(cell) -> list[dict[str, Any]]:
    """從單一時段儲存格解析所有醫師名單。"""
    # 將 <br> 換行，並用空白分隔子標籤文字，避免黏字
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
    """找到包含『日期』與門診時段表頭的 <table>。"""
    for table in soup.find_all("table"):
        first_row = table.find("tr")
        if not first_row:
            continue
        headers = [
            cell.get_text(" ", strip=True)
            for cell in first_row.find_all(["th", "td"])
        ]
        joined = " ".join(headers)
        if "日期" in joined and any(k in joined for k in SESSION_ALIASES):
            return table, headers
    return None, []


def parse_department_html(
    html: str,
    target: dict[str, str],
    ref_today: date,
) -> list[dict[str, Any]]:
    """解析單一長庚科別門診頁面 HTML，回傳標準化門診紀錄清單。"""
    soup = BeautifulSoup(html, "html.parser")
    table, headers = find_schedule_table(soup)
    if table is None:
        raise ValueError(f"找不到門診表格：{target['branch']} {target['dept']}")

    # 動態對應表頭索引到標準時段名稱（解決部分院區沒有晚間欄位的差異）
    col_map: dict[int, str] = {}
    for idx, header_text in enumerate(headers):
        for alias, canonical in SESSION_ALIASES.items():
            if alias in header_text:
                col_map[idx] = canonical
                break

    if not col_map:
        raise ValueError(f"無法辨識時段欄位：{headers}")

    records: list[dict[str, Any]] = []
    rows = table.find_all("tr")[1:]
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
                        "notes": doc["notes"],
                        "source_url": target["url"],
                    }
                )
    return records


def fetch_html(session: requests.Session, url: str, retries: int = 3) -> str:
    """抓取長庚頁面，自動處理台灣政府/醫院憑證鏈異常與重試。"""
    last_err: Exception | None = None
    verify_ssl = True

    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, headers=HEADERS, timeout=25, verify=verify_ssl)
            resp.raise_for_status()
            resp.encoding = resp.apparent_encoding or "utf-8"
            return resp.text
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

    session = requests.Session()
    all_records: list[dict[str, Any]] = []
    source_statuses: list[dict[str, Any]] = []

    for target in TARGETS:
        label = f"{target['branch']} {target['dept']}"
        try:
            html = fetch_html(session, target["url"])
            parsed = parse_department_html(html, target, today_tw)
            all_records.extend(parsed)
            source_statuses.append(
                {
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
                if r.get("branch") == target["branch"]
                and r.get("dept") == target["dept"]
                and r.get("date", "") >= today_tw.isoformat()
            ]
            all_records.extend(fallback)
            source_statuses.append(
                {
                    "dept": target["dept"],
                    "branch": target["branch"],
                    "url": target["url"],
                    "ok": False,
                    "count": len(fallback),
                    "error": str(exc),
                }
            )
        time.sleep(0.5)

    # 依日期、院區順序、時段順序、醫師姓名排序
    branch_order = {
        "基隆長庚": 1,
        "台北長庚": 2,
        "林口長庚": 3,
        "桃園長庚": 4,
        "土城醫院": 5,
    }
    session_order = {"上午": 1, "下午": 2, "晚間": 3}
    all_records.sort(
        key=lambda r: (
            r["date"],
            branch_order.get(r["branch"], 99),
            session_order.get(r["session"], 99),
            r["doctor"],
        )
    )

    payload = {
        "meta": {
            "updated_at": now_tw.isoformat(timespec="seconds"),
            "updated_display": now_tw.strftime("%Y/%m/%d %H:%M"),
            "timezone": "Asia/Taipei",
            "total_records": len(all_records),
            "departments": ["風免科", "皮膚科"],
            "branches": ["基隆長庚", "台北長庚", "林口長庚", "桃園長庚", "土城醫院"],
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

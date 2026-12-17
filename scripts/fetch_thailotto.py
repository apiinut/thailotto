#!/usr/bin/env python3
"""
Fetch historical Thai Government Lottery (สลากกินแบ่งรัฐบาล) results
from the official GLO Open Data API (https://www.glo.or.th).

Outputs:
  - data/thailotto_5y.json       : Summary dataset (รางวัลที่ 1, 3 ตัวบน, 2 ตัวบน, 2 ตัวล่าง, เลขหน้า 3 ตัว, เลขท้าย 3 ตัว, ข้างเคียง)
  - data/thailotto_5y.csv        : Flat CSV dataset ready for Excel / pandas / calculation scripts
  - data/thailotto_5y_full.json  : Complete prize breakdown (รางวัลที่ 1-5 + ข้างเคียง + เลขหน้า/ท้าย)
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import datetime as dt
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

GLO_LATEST_URL = "https://www.glo.or.th/api/lottery/getLatestLottery"
GLO_BY_YEAR_URL = "https://www.glo.or.th/api/lottery/getLotteryResultByYear"
GLO_RESULT_URL = "https://www.glo.or.th/api/checking/getLotteryResult"

HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ThaiLottoFetcher/1.0",
}


def post_json(url: str, payload: dict[str, Any], retries: int = 3, timeout: int = 20) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, data=body, headers=HEADERS, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as err:
            last_err = err
            if attempt < retries:
                time.sleep(0.8 * attempt)
    raise RuntimeError(f"Failed POST {url} payload={payload}: {last_err}")


def format_thai_date(iso_date: str) -> str:
    y, m, d = iso_date.split("-")
    return f"{d}/{m}/{int(y) + 543}"


def parse_iso_date(iso_date: str) -> dt.date:
    return dt.date.fromisoformat(iso_date)


def subtract_years(d: dt.date, years: int) -> dt.date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:
        # Handle Feb 29 -> Feb 28
        return d.replace(year=d.year - years, day=28)


def extract_numbers(prize_obj: dict[str, Any] | None) -> list[str]:
    if not prize_obj or not isinstance(prize_obj, dict):
        return []
    nums = prize_obj.get("number") or []
    return [str(item["value"]).strip() for item in nums if isinstance(item, dict) and item.get("value") is not None]


def fetch_full_draw(iso_date: str) -> dict[str, Any] | None:
    year, month, day = iso_date.split("-")
    res = post_json(GLO_RESULT_URL, {"date": day, "month": month, "year": year})
    resp = res.get("response") or {}
    result = resp.get("result")
    if not isinstance(result, dict) or not result.get("data"):
        return None
    data = result["data"]
    return {
        "date": result.get("date") or iso_date,
        "date_th": format_thai_date(result.get("date") or iso_date),
        "period": result.get("period"),
        "youtube_url": result.get("youtube_url"),
        "pdf_url": result.get("pdf_url"),
        "prizes": {
            "first": extract_numbers(data.get("first")),
            "near1": extract_numbers(data.get("near1")),
            "second": extract_numbers(data.get("second")),
            "third": extract_numbers(data.get("third")),
            "fourth": extract_numbers(data.get("fourth")),
            "fifth": extract_numbers(data.get("fifth")),
            "front3": extract_numbers(data.get("last3f")),
            "back3": extract_numbers(data.get("last3b")),
            "bottom2": extract_numbers(data.get("last2")),
        },
    }


def build_summary_record(year_item: dict[str, Any], full_item: dict[str, Any] | None) -> dict[str, Any]:
    iso_date = year_item["date"]
    raw_data = year_item.get("data") or {}

    first_list = [str(x).zfill(6) for x in (raw_data.get("first") or [])]
    bottom2_list = [str(x).zfill(2) for x in (raw_data.get("last2") or [])]
    front3_list = [str(x).zfill(3) for x in (raw_data.get("last3f") or [])]
    back3_list = [str(x).zfill(3) for x in (raw_data.get("last3b") or [])]

    first = first_list[0] if first_list else ""
    bottom2 = bottom2_list[0] if bottom2_list else ""

    near1: list[str] = []
    if full_item and full_item.get("prizes", {}).get("near1"):
        near1 = [str(x).zfill(6) for x in full_item["prizes"]["near1"]]
    elif first and first.isdigit():
        num = int(first)
        near1 = [str((num - 1) % 1_000_000).zfill(6), str((num + 1) % 1_000_000).zfill(6)]

    return {
        "date": iso_date,
        "date_th": format_thai_date(iso_date),
        "first": first,
        "top3": first[-3:] if len(first) == 6 else "",
        "top2": first[-2:] if len(first) == 6 else "",
        "bottom2": bottom2,
        "front3": sorted(front3_list),
        "back3": sorted(back3_list),
        "near1": sorted(near1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch historical Thai lottery results from GLO API.")
    parser.add_argument("--years", type=int, default=5, help="Number of years back from latest draw (default: 5)")
    parser.add_argument("--out-dir", type=Path, default=Path("data"), help="Output directory (default: data)")
    parser.add_argument("--workers", type=int, default=6, help="Concurrent workers for full prize fetch (default: 6)")
    parser.add_argument("--no-full", action="store_true", help="Skip fetching full prize breakdown (รางวัลที่ 2-5)")
    args = parser.parse_args()

    print("1/4 Checking latest draw from GLO API...")
    latest_res = post_json(GLO_LATEST_URL, {})
    latest_date_str = latest_res["response"]["date"]
    latest_date = parse_iso_date(latest_date_str)
    start_date = subtract_years(latest_date, args.years)
    print(f"    Latest draw : {latest_date_str} ({format_thai_date(latest_date_str)})")
    print(f"    Date range  : {start_date.isoformat()} -> {latest_date.isoformat()} ({args.years} years)")

    years_to_fetch = list(range(start_date.year, latest_date.year + 1))
    print(f"2/4 Fetching yearly draw lists for years {years_to_fetch[0]}-{years_to_fetch[-1]}...")

    draws_by_date: dict[str, dict[str, Any]] = {}
    for yr in years_to_fetch:
        res = post_json(GLO_BY_YEAR_URL, {"year": str(yr)})
        items = res.get("response") or []
        kept = 0
        for item in items:
            d_str = item.get("date")
            if not d_str:
                continue
            d_obj = parse_iso_date(d_str)
            if start_date <= d_obj <= latest_date:
                draws_by_date[d_str] = item
                kept += 1
        print(f"    Year {yr}: {len(items)} total draws, {kept} in range")

    sorted_dates = sorted(draws_by_date.keys())
    print(f"    Total draws in {args.years}-year window: {len(sorted_dates)}")

    full_by_date: dict[str, dict[str, Any]] = {}
    if not args.no_full:
        print(f"3/4 Fetching full prize details for {len(sorted_dates)} draws (workers={args.workers})...")
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
            future_map = {executor.submit(fetch_full_draw, d): d for d in sorted_dates}
            done_count = 0
            for fut in concurrent.futures.as_completed(future_map):
                d = future_map[fut]
                done_count += 1
                try:
                    full_item = fut.result()
                    if full_item:
                        full_by_date[d] = full_item
                except Exception as exc:
                    print(f"    [WARN] Failed full draw {d}: {exc}", file=sys.stderr)
                if done_count % 25 == 0 or done_count == len(sorted_dates):
                    print(f"    Progress: {done_count}/{len(sorted_dates)}")
    else:
        print("3/4 Skipping full prize details (--no-full).")

    summary_records = [build_summary_record(draws_by_date[d], full_by_date.get(d)) for d in sorted_dates]
    full_records = [full_by_date[d] for d in sorted_dates if d in full_by_date]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"thailotto_{args.years}y"

    summary_json_path = args.out_dir / f"{prefix}.json"
    csv_path = args.out_dir / f"{prefix}.csv"
    full_json_path = args.out_dir / f"{prefix}_full.json"

    metadata = {
        "source": "The Government Lottery Office (GLO) Official API (https://www.glo.or.th)",
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "years": args.years,
        "date_from": sorted_dates[0] if sorted_dates else None,
        "date_to": sorted_dates[-1] if sorted_dates else None,
        "total_draws": len(summary_records),
        "sort_order": "ascending (oldest -> newest)",
    }

    print(f"4/4 Writing output files to {args.out_dir}/ ...")
    with summary_json_path.open("w", encoding="utf-8") as f:
        json.dump({"metadata": metadata, "draws": summary_records}, f, ensure_ascii=False, indent=2)

    csv_fields = [
        "date",
        "date_th",
        "first",
        "top3",
        "top2",
        "bottom2",
        "front3_1",
        "front3_2",
        "back3_1",
        "back3_2",
        "near1_1",
        "near1_2",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields)
        writer.writeheader()
        for rec in summary_records:
            f3 = rec["front3"]
            b3 = rec["back3"]
            n1 = rec["near1"]
            writer.writerow(
                {
                    "date": rec["date"],
                    "date_th": rec["date_th"],
                    "first": rec["first"],
                    "top3": rec["top3"],
                    "top2": rec["top2"],
                    "bottom2": rec["bottom2"],
                    "front3_1": f3[0] if len(f3) > 0 else "",
                    "front3_2": f3[1] if len(f3) > 1 else "",
                    "back3_1": b3[0] if len(b3) > 0 else "",
                    "back3_2": b3[1] if len(b3) > 1 else "",
                    "near1_1": n1[0] if len(n1) > 0 else "",
                    "near1_2": n1[1] if len(n1) > 1 else "",
                }
            )

    if full_records:
        with full_json_path.open("w", encoding="utf-8") as f:
            json.dump({"metadata": metadata, "draws": full_records}, f, ensure_ascii=False, indent=2)

    print("Done!")
    print(f"  - {summary_json_path} ({len(summary_records)} draws)")
    print(f"  - {csv_path} ({len(summary_records)} rows)")
    if full_records:
        print(f"  - {full_json_path} ({len(full_records)} draws)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

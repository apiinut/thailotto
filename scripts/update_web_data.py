#!/usr/bin/env python3
"""
Embed the latest 5-year Thai lottery dataset (data/thailotto_5y.json)
and its 00-99 frequency table into index.html so the web app works
100% standalone offline or on GitHub Pages.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

DATA_PATH = Path("data/thailotto_5y.json")
HTML_PATH = Path("index.html")


def main() -> int:
    with DATA_PATH.open("r", encoding="utf-8") as f:
        dataset = json.load(f)

    draws = dataset["draws"]
    freq = [0] * 100
    compact_draws = []

    for d in draws:
        top2 = d["top2"]
        bot2 = d["bottom2"]
        if len(top2) == 2 and top2.isdigit():
            freq[int(top2)] += 1
        if len(bot2) == 2 and bot2.isdigit():
            freq[int(bot2)] += 1
        compact_draws.append(
            {
                "date": d["date"],
                "date_th": d["date_th"],
                "first": d["first"],
                "top3": d["top3"],
                "top2": top2,
                "bottom2": bot2,
                "front3": d.get("front3", []),
                "back3": d.get("back3", []),
                "teacherRaw": "",
            }
        )

    html = HTML_PATH.read_text(encoding="utf-8")

    freq_json = json.dumps(freq, separators=(",", ":"))
    db_json = json.dumps({"draws": compact_draws}, ensure_ascii=False, separators=(",", ":"))

    new_html, n1 = re.subn(
        r"const THAI_5Y_FREQ = (?:/\*__THAI_5Y_FREQ__\*/)?\[[^\]]*\];",
        f"const THAI_5Y_FREQ = {freq_json};",
        html,
        count=1,
    )
    new_html, n2 = re.subn(
        r"const INITIAL_DB = (?:/\*__INITIAL_DB__\*/)?\{.*?\};",
        f"const INITIAL_DB = {db_json};",
        new_html,
        count=1,
        flags=re.DOTALL,
    )

    if n1 != 1 or n2 != 1:
        raise RuntimeError(f"Failed to replace placeholders in {HTML_PATH} (freq={n1}, db={n2})")

    HTML_PATH.write_text(new_html, encoding="utf-8")
    print(f"Updated {HTML_PATH}: embedded {len(compact_draws)} draws and 100-bin frequency table.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

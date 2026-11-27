#!/usr/bin/env python3
"""Fetch Vietcombank XML (primary) + ExchangeRate-API (fallback) and emit rates.json."""

from __future__ import annotations

import json
import math
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

VCB_URL = "https://portal.vietcombank.com.vn/Usercontrols/TVPortal.TyGia/pXML.aspx"
ER_API_URL = "https://open.er-api.com/v6/latest/VND"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; VNTienRatesBot/1.0)",
    "Accept": "application/xml, application/json, text/xml, */*",
}

CURRENCY_META: dict[str, tuple[str, int]] = {
    "USD": ("$", 2),
    "EUR": ("€", 2),
    "CNY": ("¥", 2),
    "JPY": ("¥", 0),
    "KRW": ("₩", 0),
    "GBP": ("£", 2),
    "AUD": ("A$", 2),
    "THB": ("฿", 2),
    "SGD": ("S$", 2),
    "TWD": ("NT$", 0),
    "CAD": ("C$", 2),
    "HKD": ("HK$", 2),
    "MYR": ("RM", 2),
    "CHF": ("CHF ", 2),
}


def fetch_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} for {url}")
        return resp.read().decode("utf-8", errors="replace")


def parse_vcb_number(raw: str | None) -> float | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip()
    if not cleaned or cleaned == "-":
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return val if math.isfinite(val) and val > 0 else None


def fetch_vcb() -> dict[str, dict]:
    xml_text = fetch_text(VCB_URL)
    root = ET.fromstring(xml_text.lstrip("\ufeff").strip())
    result: dict[str, dict] = {}
    for elem in root.iter("Exrate"):
        code = (elem.attrib.get("CurrencyCode") or "").strip().upper()
        if code not in CURRENCY_META:
            continue
        buy_cash = parse_vcb_number(elem.attrib.get("Buy"))
        buy_transfer = parse_vcb_number(elem.attrib.get("Transfer"))
        sell = parse_vcb_number(elem.attrib.get("Sell"))
        buy_ref = buy_cash or buy_transfer
        if buy_ref is not None and sell is not None:
            mid = (buy_ref + sell) / 2.0
        else:
            mid = sell or buy_ref
        if mid is None or not math.isfinite(mid) or mid <= 0:
            continue
        symbol, decimals = CURRENCY_META[code]
        result[code] = {
            "code": code,
            "symbol": symbol,
            "decimals": decimals,
            "mid": round(mid, 4),
            "source": "VCB",
        }
    return result


def fetch_er_api() -> dict[str, dict]:
    data = json.loads(fetch_text(ER_API_URL))
    rates_map = data.get("rates")
    if not isinstance(rates_map, dict):
        return {}
    result: dict[str, dict] = {}
    for code, (symbol, decimals) in CURRENCY_META.items():
        raw = rates_map.get(code)
        if not isinstance(raw, (int, float)) or raw <= 0:
            continue
        mid = 1.0 / float(raw)
        if not math.isfinite(mid) or mid <= 0:
            continue
        result[code] = {
            "code": code,
            "symbol": symbol,
            "decimals": decimals,
            "mid": round(mid, 4),
            "source": "ER-API",
        }
    return result


def main() -> int:
    out_path = Path(sys.argv[1] if len(sys.argv) > 1 else "public/rates.json")
    vcb_rates: dict[str, dict] = {}
    er_rates: dict[str, dict] = {}

    try:
        vcb_rates = fetch_vcb()
        print(f"Fetched {len(vcb_rates)} rates from Vietcombank.")
    except Exception as exc:
        print(f"Vietcombank fetch failed ({exc}); using fallback.", file=sys.stderr)

    try:
        er_rates = fetch_er_api()
        print(f"Fetched {len(er_rates)} rates from ExchangeRate-API.")
    except Exception as exc:
        print(f"ExchangeRate-API fetch failed ({exc}).", file=sys.stderr)

    merged = [
        vcb_rates[code] if code in vcb_rates else er_rates[code]
        for code in CURRENCY_META
        if code in vcb_rates or code in er_rates
    ]
    if not merged:
        print("Error: both rate providers returned 0 rates.", file=sys.stderr)
        return 1

    payload = {
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rates": merged,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out_path.parent / ".nojekyll").write_text("", encoding="utf-8")
    print(f"Wrote {len(merged)} exchange rates to {out_path}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

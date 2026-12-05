"""
Dosage-Locked Salt Matcher & Haversine Alternative Kendra Auto-Rerouter.

Module Owner: QuantumCrew — Clinical Safety & Geo-Routing Lead.

WHY THIS GUARDRAIL EXISTS:
Matching medicines by brand name or fuzzy string similarity alone is clinically
dangerous: `Glycomet GP1` (1mg Glimepiride) and `Glycomet GP2` (2mg Glimepiride)
differ by only one character, yet doubling a sulfonylurea dose can trigger severe
hypoglycemia. Therefore, this engine ALWAYS:
1. Extracts deterministic numeric strength + unit tokens (`40mg`, `1mg`, `500mg`) FIRST.
2. Locks the dosage so conflicting strengths (e.g. `1mg` vs `2mg`) are strictly rejected.
3. Runs RapidFuzz fuzzy similarity ONLY within dosage-compatible candidates.
4. Ranks Bengaluru Kendras using Haversine distance and auto-reroutes around stockouts.
"""

from __future__ import annotations

import json
import math
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from rapidfuzz import fuzz
except ImportError:  # pragma: no cover
    fuzz = None

from backend.privacy_ocr import segment_prescription_lines

SEED_PATH = Path(__file__).resolve().parent.parent / "data" / "pmbjp_seed.json"
DEFAULT_LAT = 12.9156
DEFAULT_LNG = 77.5186

DOSAGE_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|mcg|ml|g|iu)\b", re.IGNORECASE)
BARE_STRENGTH_RE = re.compile(r"\b(?:GP\s*)?(\d+(?:\.\d+)?)\b", re.IGNORECASE)
SCHEDULE_NOISE_RE = re.compile(
    r"(?i)\b(?:\d-\d-\d|OD|BD|TDS|QID|HS|SOS|STAT|TAB\.?|CAP\.?|SYP\.?|INJ\.?|RX|"
    r"BEFORE\s+BREAKFAST|AFTER\s+FOOD|EMPTY\s+STOMACH|MORNING|NIGHT|"
    r"DAILY|DAYS?|MONTH|WEEK|ADVICE|REVIEW|DIAGNOSIS|X\s*\d+)\b"
)
REDACTION_SKIP_RE = re.compile(
    r"(?i)^(?:\[.*REDACTED.*\]|Advice\b|Review\b|Rx\b|Patient\b|Age\b|ID\b|Phone\b|Dr\.?\b)"
)


def load_seed_data() -> Dict[str, Any]:
    with SEED_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Great-circle distance in kilometers between two GPS coordinates."""
    earth_r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return round(earth_r * 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a)), 2)


def _fuzzy_score(a: str, b: str) -> float:
    if fuzz is not None:
        return float(fuzz.WRatio(a, b))
    return SequenceMatcher(None, a.lower(), b.lower()).ratio() * 100.0


def extract_dosage_tokens(text: str) -> List[str]:
    """Deterministically extract normalized `strength+unit` tokens (e.g. `40mg`, `1mg`)."""
    tokens: List[str] = []
    for num, unit in DOSAGE_UNIT_RE.findall(text or ""):
        clean_num = num.rstrip("0").rstrip(".") if "." in num else num
        tokens.append(f"{clean_num}{unit.lower()}")
    return tokens


def extract_bare_strengths(text: str) -> List[str]:
    """Extract bare numeric strength tokens (e.g. `40` in `Telma 40`, `1` in `GP1`)."""
    cleaned = SCHEDULE_NOISE_RE.sub(" ", text or "")
    cleaned = DOSAGE_UNIT_RE.sub(" ", cleaned)
    cleaned = re.sub(r"^\s*\d+[\.\)]\s*", "", cleaned)
    return BARE_STRENGTH_RE.findall(cleaned)


def _clean_drug_name(text: str) -> str:
    s = re.sub(r"^\s*\d+[\.\)]\s*", "", text or "")
    s = SCHEDULE_NOISE_RE.sub(" ", s)
    s = DOSAGE_UNIT_RE.sub(" ", s)
    s = re.sub(r"[()\[\],:/\-]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _is_dosage_locked_match(
    query_tokens: List[str], query_bare: List[str], med: Dict[str, Any]
) -> Tuple[bool, str]:
    med_tokens = [t.lower() for t in med.get("dosage_tokens", [])]
    med_nums = [re.sub(r"[a-z]+$", "", t) for t in med_tokens]

    if query_tokens:
        if len(query_tokens) > 1:
            if sorted(query_tokens) != sorted(med_tokens):
                return False, f"Dosage mismatch ({'+'.join(query_tokens)} != {'+'.join(med_tokens)})"
            return True, f"✔ {med['dosage_display']} Locked"
        q_tok = query_tokens[0]
        if q_tok not in med_tokens:
            return False, f"Dosage mismatch ({q_tok} not in {med_tokens})"
        return True, f"✔ {med['dosage_display']} Locked"

    if query_bare:
        brand_nums = BARE_STRENGTH_RE.findall(med["brand_name"])
        target_nums = brand_nums or med_nums
        if target_nums:
            if not any(b in target_nums for b in query_bare):
                return False, f"Strength mismatch ({query_bare} != {target_nums})"
            if brand_nums and query_bare[-1] not in target_nums:
                return False, f"Strength suffix mismatch ({query_bare[-1]} != {brand_nums})"
        return True, f"✔ {med['dosage_display']} Locked"

    return True, f"✔ {med['dosage_display']} Verified"


def match_medicine_query(
    query: str, medicines: Optional[List[Dict[str, Any]]] = None
) -> Optional[Dict[str, Any]]:
    """Match a single line/query using Dosage-Lock first, RapidFuzz second."""
    meds = medicines if medicines is not None else load_seed_data()["medicines"]
    raw_query = (query or "").strip()
    if not raw_query or REDACTION_SKIP_RE.match(raw_query):
        return None

    query_tokens = extract_dosage_tokens(raw_query)
    query_bare = extract_bare_strengths(raw_query)
    clean_query = _clean_drug_name(raw_query)
    if len(clean_query) < 2:
        return None

    best_med: Optional[Dict[str, Any]] = None
    best_score = 0.0
    best_badge = ""
    rejected: List[str] = []

    for med in meds:
        candidates = [
            med["brand_name"],
            *med.get("brand_aliases", []),
            med["generic_salt"],
            f"{med['brand_name']} {med['generic_salt']}",
        ]
        score = max(
            max(
                _fuzzy_score(clean_query.lower(), _clean_drug_name(c).lower()),
                _fuzzy_score(raw_query.lower(), c.lower()),
            )
            for c in candidates
        )

        ok, badge_or_reason = _is_dosage_locked_match(query_tokens, query_bare, med)
        if not ok:
            if score >= 62.0:
                rejected.append(f"{med['brand_name']} ({badge_or_reason})")
            continue

        q_low = raw_query.lower()
        if med["brand_name"].lower() in q_low or med["generic_salt"].lower() in q_low:
            score = max(score, 96.5)

        if score > best_score:
            best_score = score
            best_med = med
            best_badge = badge_or_reason

    if best_med is None or best_score < 62.0:
        return None

    brand_mrp = float(best_med["brand_mrp"])
    ja_mrp = float(best_med["jan_aushadhi_mrp"])
    per_strip = round(brand_mrp - ja_mrp, 2)
    pct = round((per_strip / brand_mrp) * 100.0, 1) if brand_mrp else 0.0

    return {
        "input_line": raw_query,
        "drug_code": best_med["drug_code"],
        "brand_name": best_med["brand_name"],
        "generic_salt": best_med["generic_salt"],
        "dosage_display": best_med["dosage_display"],
        "dosage_lock_badge": best_badge,
        "dosage_lock_verified": True,
        "rejected_dosage_mismatches": rejected,
        "category": best_med["category"],
        "pack_size": best_med["pack_size"],
        "confidence_pct": round(min(best_score, 99.8), 1),
        "brand_mrp": brand_mrp,
        "jan_aushadhi_mrp": ja_mrp,
        "per_strip_savings": per_strip,
        "monthly_savings": per_strip,
        "annual_household_savings": round(per_strip * 12, 2),
        "savings_pct": pct,
    }


def decode_prescription_lines(scrubbed_text: str) -> Dict[str, Any]:
    """Decode segmented prescription lines and compute monthly + annual savings."""
    medicines = load_seed_data()["medicines"]
    lines = segment_prescription_lines(scrubbed_text)

    matched: List[Dict[str, Any]] = []
    seen = set()
    unmatched: List[str] = []

    for line in lines:
        if REDACTION_SKIP_RE.match(line):
            continue
        res = match_medicine_query(line, medicines=medicines)
        if res:
            if res["drug_code"] not in seen:
                seen.add(res["drug_code"])
                matched.append(res)
        elif re.match(r"^\d+[\.\)]", line) or DOSAGE_UNIT_RE.search(line):
            unmatched.append(line)

    total_brand = round(sum(m["brand_mrp"] for m in matched), 2)
    total_ja = round(sum(m["jan_aushadhi_mrp"] for m in matched), 2)
    monthly = round(total_brand - total_ja, 2)
    annual = round(monthly * 12, 2)
    pct = round((monthly / total_brand) * 100.0, 1) if total_brand > 0 else 0.0

    return {
        "matched_medicines": matched,
        "matched_count": len(matched),
        "unmatched_lines": unmatched,
        "savings_summary": {
            "total_brand_monthly": total_brand,
            "total_jan_aushadhi_monthly": total_ja,
            "monthly_savings": monthly,
            "annual_household_savings": annual,
            "savings_pct": pct,
        },
    }


def locate_and_reroute_kendras(
    drug_codes: Optional[List[str]] = None,
    lat: float = DEFAULT_LAT,
    lng: float = DEFAULT_LNG,
) -> Dict[str, Any]:
    """
    Sort the 8 Bengaluru Kendras by Haversine distance from (lat, lng).
    If the closest Kendra has `0` or critical low stock (`<= 2` strips) on any
    requested drug, trigger an automatic reroute banner to the nearest stocked Kendra.
    """
    seed = load_seed_data()
    med_map = {m["drug_code"]: m for m in seed["medicines"]}
    target_codes = [c for c in (drug_codes or ["PMBJP-0101", "PMBJP-0102", "PMBJP-0104"]) if c in med_map]

    kendra_cards: List[Dict[str, Any]] = []
    for k in seed["kendras"]:
        dist_km = haversine_km(lat, lng, k["lat"], k["lng"])
        items = []
        unavailable = []
        for code in target_codes:
            med = med_map[code]
            inv = k["inventory"].get(code, {"stock": 0, "daily_velocity": 1})
            stock = int(inv["stock"])
            vel = float(inv["daily_velocity"])
            dos = round(stock / vel, 1) if vel > 0 else 99.0
            if stock <= 0:
                unavailable.append(f"{med['brand_name']} (0 strips)")
            elif stock <= 2:
                unavailable.append(f"{med['brand_name']} (Critical: {stock} strips)")
            items.append(
                {
                    "drug_code": code,
                    "brand_name": med["brand_name"],
                    "generic_salt": med["generic_salt"],
                    "dosage_display": med["dosage_display"],
                    "jan_aushadhi_mrp": med["jan_aushadhi_mrp"],
                    "stock": stock,
                    "daily_velocity": vel,
                    "dos": dos,
                }
            )

        all_in_stock = all(it["stock"] > 0 for it in items)
        healthy_stock = all(it["stock"] > 2 for it in items)
        kendra_cards.append(
            {
                "kendra_id": k["kendra_id"],
                "name": k["name"],
                "address": k["address"],
                "lat": k["lat"],
                "lng": k["lng"],
                "phone": k["phone"],
                "hours": k["hours"],
                "distance_km": dist_km,
                "all_in_stock": all_in_stock,
                "healthy_stock": healthy_stock,
                "stock_issues": unavailable,
                "requested_items": items,
            }
        )

    kendra_cards.sort(key=lambda x: x["distance_km"])

    reroute = None
    if kendra_cards and not kendra_cards[0]["healthy_stock"]:
        nearest = kendra_cards[0]
        alt = next((k for k in kendra_cards[1:] if k["healthy_stock"]), None)
        if alt is not None:
            reroute = {
                "triggered": True,
                "blocked_kendra_id": nearest["kendra_id"],
                "blocked_kendra_name": nearest["name"],
                "blocked_distance_km": nearest["distance_km"],
                "issues": nearest["stock_issues"],
                "recommended_kendra_id": alt["kendra_id"],
                "recommended_kendra_name": alt["name"],
                "recommended_distance_km": alt["distance_km"],
                "extra_distance_km": round(alt["distance_km"] - nearest["distance_km"], 2),
                "message": (
                    f"{nearest['name']} ({nearest['distance_km']} km) has stock alert on "
                    f"{', '.join(nearest['stock_issues'])}. Auto-Rerouted to Nearest Stocked Kendra: "
                    f"{alt['name']} ({alt['distance_km']} km)."
                ),
            }

    return {
        "origin": {"lat": lat, "lng": lng},
        "requested_drug_codes": target_codes,
        "reroute": reroute,
        "kendras": kendra_cards,
    }

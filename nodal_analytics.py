"""
District Nodal Officer Predictive Analytics, Atomic Transfers & Impact Simulator.

Module Owner: QuantumCrew — Supply Chain & Analytics Lead.

WHY THIS ENGINE EXISTS:
Static pharmacy locators fail when shelves run empty because District Nodal
Officers lack real-time Days-of-Stock (DoS) visibility. This module:
1. Calculates `DoS = current_stock / daily_velocity` across all 8 Bengaluru Kendras
   to flag critical stockout risks (`DoS <= 3 days`) before shelves hit zero.
2. Pairs each critical Kendra with an optimal surplus donor Kendra and executes
   atomic inter-Kendra stock transfers directly in the live JSON state + audit log.
3. Simulates PMBI Point-of-Sale (POS) end-of-day dispensing batches so officers
   can stress-test DoS recalculations live.
4. Supports 15-minute counter strip reservations with pickup tokens for citizens.
5. Models Stage A & B scale projections (8 → 1,400+ Karnataka → 20,500+ India Kendras).
"""

from __future__ import annotations

import csv
import io
import json
import math
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.matcher_engine import haversine_km

ROOT_DIR = Path(__file__).resolve().parent.parent
LIVE_JSON_PATH = ROOT_DIR / "data" / "pmbjp_seed.json"
BASELINE_JSON_PATH = ROOT_DIR / "data" / "pmbjp_baseline.json"
AUDIT_LOG_PATH = ROOT_DIR / "data" / "nodal_audit_log.json"

_STATE_LOCK = threading.Lock()


ROUND1_FEEDBACK_AUDIT: List[Dict[str, Any]] = [
    {
        "id": "R1-FB-01",
        "title": "Zero-Retention RAM Purge & Receipt",
        "jury_feedback": "Never store patient prescription images or PII on disk or in a database.",
        "resolution": "Implemented strict io.BytesIO / bytearray processing in privacy_ocr.py with deterministic regex PII redaction and RAM_PURGED: True cryptographic receipts.",
        "module": "backend/privacy_ocr.py",
        "status": "Implemented",
    },
    {
        "id": "R1-FB-02",
        "title": "Pharmacist Dosage-Lock Verification Badge",
        "jury_feedback": "Fuzzy matching alone risks swapping strengths such as 1mg vs 2mg on chronic prescriptions.",
        "resolution": "Added deterministic strength+unit extraction before RapidFuzz matching plus explicit '✔ 40mg Locked' verification badges in UI.",
        "module": "backend/matcher_engine.py",
        "status": "Implemented",
    },
    {
        "id": "R1-FB-03",
        "title": "15-Min Counter Reservation Hold & Auto-Reroute",
        "jury_feedback": "Patients need confidence that stock won't vanish while commuting to a rerouted Kendra.",
        "resolution": "Built 1-Tap Reserve Strip (15-Min Hold) with atomic live inventory decrement and instant pickup token generation (PKP-XXXXXX).",
        "module": "backend/nodal_analytics.py",
        "status": "Implemented",
    },
    {
        "id": "R1-FB-04",
        "title": "POS Daily CSV Sync Simulator",
        "jury_feedback": "Show how PMBI Point-of-Sale counters update daily dispensing velocity and DoS without manual entry.",
        "resolution": "Added PMBI POS end-of-day CSV / batch dispensing simulator that decrements stock and recalculates DoS alerts in real time.",
        "module": "backend/nodal_analytics.py",
        "status": "Implemented",
    },
    {
        "id": "R1-FB-05",
        "title": "District Nodal Inter-Kendra Redistribution",
        "jury_feedback": "Empower District Nodal Officers to rebalance surplus stock to critical Kendras in one click.",
        "resolution": "Implemented live DoS risk matrix (Red <= 3d, Amber 3-6d, Green > 6d) with 1-click atomic inter-Kendra transfers and audit trail.",
        "module": "backend/nodal_analytics.py",
        "status": "Implemented",
    },
]


def _read_live_state() -> Dict[str, Any]:
    with LIVE_JSON_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _write_live_state(state: Dict[str, Any]) -> None:
    with LIVE_JSON_PATH.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)


def _read_audit_log() -> List[Dict[str, Any]]:
    if not AUDIT_LOG_PATH.exists():
        return []
    with AUDIT_LOG_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _append_audit_event(event: Dict[str, Any]) -> None:
    logs = _read_audit_log()
    logs.insert(0, event)
    with AUDIT_LOG_PATH.open("w", encoding="utf-8") as fh:
        json.dump(logs[:40], fh, indent=2)


def reset_live_state() -> Dict[str, Any]:
    """Restore live JSON state from baseline seed and clear audit trail."""
    with _STATE_LOCK:
        with BASELINE_JSON_PATH.open("r", encoding="utf-8") as fh:
            baseline = json.load(fh)
        _write_live_state(baseline)
        if AUDIT_LOG_PATH.exists():
            AUDIT_LOG_PATH.unlink()
    return {"status": "reset", "message": "Live Bengaluru PMBJP state restored to baseline."}


def _classify_dos(stock: int, velocity: float) -> Dict[str, Any]:
    dos = round(stock / velocity, 1) if velocity > 0 else 99.0
    if stock <= 0 or dos <= 3.0:
        status = "CRITICAL"
    elif dos <= 6.0:
        status = "WARNING"
    else:
        status = "HEALTHY"
    return {"dos": dos, "status": status}


def reserve_kendra_strips(kendra_id: str, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Execute a 1-Tap 15-Minute Counter Reservation Hold.
    Atomically decrements live JSON inventory and emits a pickup token.
    """
    if not items:
        raise ValueError("No medicines provided for reservation.")

    with _STATE_LOCK:
        state = _read_live_state()
        med_map = {m["drug_code"]: m for m in state["medicines"]}
        kendra = next((k for k in state["kendras"] if k["kendra_id"] == kendra_id), None)
        if not kendra:
            raise ValueError(f"Unknown Kendra ID: {kendra_id}")

        reserved_items = []
        for item in items:
            code = item["drug_code"]
            qty = max(1, int(item.get("quantity", 1)))
            if code not in kendra["inventory"] or code not in med_map:
                raise ValueError(f"Drug {code} not carried at {kendra['name']}")
            current_stock = int(kendra["inventory"][code]["stock"])
            if current_stock < qty:
                raise ValueError(
                    f"Insufficient stock for {med_map[code]['brand_name']} at {kendra['name']}: "
                    f"available {current_stock}, requested {qty}."
                )

        # Apply decrements after validating all lines
        for item in items:
            code = item["drug_code"]
            qty = max(1, int(item.get("quantity", 1)))
            kendra["inventory"][code]["stock"] -= qty
            med = med_map[code]
            reserved_items.append(
                {
                    "drug_code": code,
                    "brand_name": med["brand_name"],
                    "generic_salt": med["generic_salt"],
                    "dosage_display": med["dosage_display"],
                    "quantity": qty,
                    "remaining_stock": kendra["inventory"][code]["stock"],
                    "jan_aushadhi_mrp": med["jan_aushadhi_mrp"],
                }
            )

        _write_live_state(state)

        now = datetime.now(timezone.utc)
        expires = now + timedelta(minutes=15)
        pickup_token = f"PKP-{secrets.token_hex(3).upper()}"

        _append_audit_event(
            {
                "event_id": pickup_token,
                "type": "RESERVATION_HOLD",
                "kendra_id": kendra_id,
                "kendra_name": kendra["name"],
                "summary": f"15-Min Hold for {len(reserved_items)} item(s)",
                "timestamp": now.isoformat(),
            }
        )

    return {
        "success": True,
        "pickup_token": pickup_token,
        "kendra_id": kendra_id,
        "kendra_name": kendra["name"],
        "hold_duration": "15 Minutes",
        "created_at": now.isoformat(),
        "expires_at": expires.isoformat(),
        "reserved_items": reserved_items,
    }


def compute_nodal_dashboard() -> Dict[str, Any]:
    """
    Compute DoS risk matrix across all 8 Bengaluru Kendras and pair every
    critical Kendra (`DoS <= 3 days`) with the optimal surplus donor Kendra.
    """
    with _STATE_LOCK:
        state = _read_live_state()
        audit_logs = _read_audit_log()

    med_map = {m["drug_code"]: m for m in state["medicines"]}
    kendra_map = {k["kendra_id"]: k for k in state["kendras"]}

    matrix: List[Dict[str, Any]] = []
    surplus_by_drug: Dict[str, List[Dict[str, Any]]] = {}
    critical_list: List[Dict[str, Any]] = []

    critical_count = 0
    warning_count = 0
    healthy_count = 0

    per_kendra_health: List[Dict[str, Any]] = []

    for k in state["kendras"]:
        k_crit = 0
        k_warn = 0
        k_healthy = 0
        for code, inv in k["inventory"].items():
            med = med_map[code]
            stock = int(inv["stock"])
            vel = float(inv["daily_velocity"])
            dos_info = _classify_dos(stock, vel)
            dos = dos_info["dos"]
            status = dos_info["status"]

            if status == "CRITICAL":
                critical_count += 1
                k_crit += 1
            elif status == "WARNING":
                warning_count += 1
                k_warn += 1
            else:
                healthy_count += 1
                k_healthy += 1

            cell = {
                "kendra_id": k["kendra_id"],
                "kendra_name": k["name"],
                "drug_code": code,
                "brand_name": med["brand_name"],
                "generic_salt": med["generic_salt"],
                "dosage_display": med["dosage_display"],
                "stock": stock,
                "daily_velocity": vel,
                "dos": dos,
                "status": status,
            }
            matrix.append(cell)
            if status == "CRITICAL":
                critical_list.append(cell)
            if dos > 10.0 and stock >= int(math.ceil(vel * 6)) + 20:
                surplus_by_drug.setdefault(code, []).append(
                    {
                        "kendra_id": k["kendra_id"],
                        "kendra_name": k["name"],
                        "lat": k["lat"],
                        "lng": k["lng"],
                        "stock": stock,
                        "daily_velocity": vel,
                        "dos": dos,
                    }
                )

        per_kendra_health.append(
            {
                "kendra_id": k["kendra_id"],
                "kendra_name": k["name"],
                "critical": k_crit,
                "warning": k_warn,
                "healthy": k_healthy,
            }
        )

    priority = {"CRITICAL": 0, "WARNING": 1, "HEALTHY": 2}
    matrix.sort(key=lambda x: (priority[x["status"]], x["dos"], x["kendra_id"]))

    recommendations: List[Dict[str, Any]] = []
    for crit in critical_list:
        target_k = kendra_map[crit["kendra_id"]]
        donors = surplus_by_drug.get(crit["drug_code"], [])
        if not donors:
            continue

        # Score donors balancing high surplus stock and short Haversine distance
        best_donor = max(
            donors,
            key=lambda d: (
                d["stock"]
                - haversine_km(target_k["lat"], target_k["lng"], d["lat"], d["lng"]) * 5.0
            ),
        )
        dist_km = haversine_km(
            target_k["lat"], target_k["lng"], best_donor["lat"], best_donor["lng"]
        )
        needed = max(20, int(math.ceil(crit["daily_velocity"] * 7 - crit["stock"])))
        donor_cap = max(10, int(best_donor["stock"] - math.ceil(best_donor["daily_velocity"] * 6)))
        transfer_qty = min(30, needed, donor_cap) if crit["stock"] <= 5 else min(needed, donor_cap, 35)
        if transfer_qty <= 0:
            continue

        recommendations.append(
            {
                "recommendation_id": f"REC-{crit['kendra_id']}-{crit['drug_code']}",
                "drug_code": crit["drug_code"],
                "brand_name": crit["brand_name"],
                "generic_salt": crit["generic_salt"],
                "dosage_display": crit["dosage_display"],
                "target_kendra_id": crit["kendra_id"],
                "target_kendra_name": crit["kendra_name"],
                "target_stock": crit["stock"],
                "target_dos": crit["dos"],
                "source_kendra_id": best_donor["kendra_id"],
                "source_kendra_name": best_donor["kendra_name"],
                "source_stock": best_donor["stock"],
                "source_dos": best_donor["dos"],
                "distance_km": dist_km,
                "recommended_qty": transfer_qty,
                "projected_target_dos": round(
                    (crit["stock"] + transfer_qty) / crit["daily_velocity"], 1
                ),
            }
        )

    return {
        "summary": {
            "total_kendras": len(state["kendras"]),
            "total_medicines": len(state["medicines"]),
            "critical_alerts": critical_count,
            "warning_alerts": warning_count,
            "healthy_cells": healthy_count,
        },
        "per_kendra_health": per_kendra_health,
        "recommendations": recommendations,
        "health_matrix": matrix,
        "audit_logs": audit_logs,
    }


def execute_inter_kendra_transfer(
    source_kendra_id: str,
    target_kendra_id: str,
    drug_code: str,
    quantity: int,
) -> Dict[str, Any]:
    """Atomically transfer strips between Kendras in the live JSON state and log audit entry."""
    qty = int(quantity)
    if qty <= 0:
        raise ValueError("Transfer quantity must be positive.")
    if source_kendra_id == target_kendra_id:
        raise ValueError("Source and target Kendras must differ.")

    with _STATE_LOCK:
        state = _read_live_state()
        med_map = {m["drug_code"]: m for m in state["medicines"]}
        src = next((k for k in state["kendras"] if k["kendra_id"] == source_kendra_id), None)
        tgt = next((k for k in state["kendras"] if k["kendra_id"] == target_kendra_id), None)

        if not src or not tgt or drug_code not in med_map:
            raise ValueError("Invalid source Kendra, target Kendra, or drug code.")

        src_inv = src["inventory"].get(drug_code)
        tgt_inv = tgt["inventory"].get(drug_code)
        if not src_inv or not tgt_inv:
            raise ValueError("Drug not tracked at selected Kendras.")
        if src_inv["stock"] < qty:
            raise ValueError(
                f"Insufficient surplus at {src['name']}: available {src_inv['stock']}, requested {qty}."
            )

        src_inv["stock"] -= qty
        tgt_inv["stock"] += qty
        _write_live_state(state)

        transfer_id = f"TRF-{secrets.token_hex(3).upper()}"
        now_iso = datetime.now(timezone.utc).isoformat()
        med = med_map[drug_code]
        _append_audit_event(
            {
                "event_id": transfer_id,
                "type": "INTER_KENDRA_TRANSFER",
                "drug_code": drug_code,
                "brand_name": med["brand_name"],
                "source_kendra_id": source_kendra_id,
                "source_name": src["name"],
                "target_kendra_id": target_kendra_id,
                "target_name": tgt["name"],
                "quantity": qty,
                "summary": f"Transferred {qty} strips of {med['brand_name']} from {src['name']} → {tgt['name']}",
                "timestamp": now_iso,
            }
        )

    return {
        "success": True,
        "transfer_id": transfer_id,
        "source_kendra_id": source_kendra_id,
        "source_kendra_name": src["name"],
        "target_kendra_id": target_kendra_id,
        "target_kendra_name": tgt["name"],
        "drug_code": drug_code,
        "brand_name": med["brand_name"],
        "quantity": qty,
        "new_source_stock": src_inv["stock"],
        "new_target_stock": tgt_inv["stock"],
        "executed_at": now_iso,
    }


def simulate_pos_daily_sync(csv_text: Optional[str] = None) -> Dict[str, Any]:
    """
    Simulate an end-of-day PMBI Point-of-Sale dispensing batch (from uploaded CSV
    or automatic daily velocity dispensing) to watch DoS metrics recalculate live.
    """
    with _STATE_LOCK:
        state = _read_live_state()
        kendra_map = {k["kendra_id"]: k for k in state["kendras"]}
        dispensed_total = 0
        lines_processed = 0

        if csv_text and csv_text.strip():
            reader = csv.DictReader(io.StringIO(csv_text.strip()))
            for row in reader:
                kid = (row.get("kendra_id") or "").strip()
                code = (row.get("drug_code") or "").strip()
                qty = int(row.get("dispensed_qty") or 0)
                if kid in kendra_map and code in kendra_map[kid]["inventory"] and qty > 0:
                    inv = kendra_map[kid]["inventory"][code]
                    actual = min(inv["stock"], qty)
                    inv["stock"] -= actual
                    dispensed_total += actual
                    lines_processed += 1
        else:
            # Simulate 1 full day of dispensing across all 8 Kendras using daily_velocity
            for k in state["kendras"]:
                for code, inv in k["inventory"].items():
                    vel = int(round(float(inv["daily_velocity"])))
                    actual = min(inv["stock"], vel)
                    inv["stock"] -= actual
                    dispensed_total += actual
                    lines_processed += 1

        _write_live_state(state)
        now_iso = datetime.now(timezone.utc).isoformat()
        sync_id = f"POS-{secrets.token_hex(3).upper()}"
        _append_audit_event(
            {
                "event_id": sync_id,
                "type": "POS_DAILY_SYNC",
                "summary": f"PMBI POS EOD Sync processed {lines_processed} SKUs ({dispensed_total} strips dispensed)",
                "timestamp": now_iso,
            }
        )

    return {
        "sync_id": sync_id,
        "lines_processed": lines_processed,
        "strips_dispensed": dispensed_total,
        "timestamp": now_iso,
    }


def compute_impact_metrics(kendra_count: int = 8) -> Dict[str, Any]:
    """
    Stage A & Stage B Impact Simulator:
    Project annual household savings (₹ Crores), chronic patients served,
    and prevented stockout incidents from 8 Bengaluru Kendras up to 20,500+ India Kendras.
    """
    k = max(1, min(25000, int(kendra_count)))
    # Conservative per-Kendra monthly assumptions grounded in our Chronic Rx math:
    # ~180 chronic patients / Kendra / month saving avg ₹496/month (₹5,952/year)
    patients_per_kendra = 180
    avg_annual_savings_per_patient_inr = 5952.0
    total_patients = k * patients_per_kendra
    annual_savings_inr = total_patients * avg_annual_savings_per_patient_inr
    annual_savings_crores = round(annual_savings_inr / 1e7, 2)

    # Stockout incidents prevented via DoS early-warning & auto-reroute (~3.5/Kendra/month)
    prevented_stockouts_annual = int(round(k * 3.5 * 12))
    rx_decoded_annual = int(total_patients * 12)

    if k <= 50:
        tier = "Stage A: Bengaluru Pilot Network"
    elif k <= 2000:
        tier = "Stage B: Karnataka State Rollout"
    else:
        tier = "National Scale: Pan-India PMBJP Network"

    return {
        "kendra_count": k,
        "deployment_tier": tier,
        "chronic_patients_served": total_patients,
        "prescriptions_decoded_annual": rx_decoded_annual,
        "annual_citizen_savings_inr": round(annual_savings_inr),
        "annual_citizen_savings_crores": annual_savings_crores,
        "prevented_stockouts_annual": prevented_stockouts_annual,
        "milestones": [
            {"label": "Bengaluru Pilot (8)", "kendras": 8, "crores": round((8 * patients_per_kendra * avg_annual_savings_per_patient_inr) / 1e7, 2)},
            {"label": "Karnataka (1,400)", "kendras": 1400, "crores": round((1400 * patients_per_kendra * avg_annual_savings_per_patient_inr) / 1e7, 2)},
            {"label": "India PMBJP (20,500)", "kendras": 20500, "crores": round((20500 * patients_per_kendra * avg_annual_savings_per_patient_inr) / 1e7, 2)},
        ],
    }

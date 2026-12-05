"""
AushadhiSetu FastAPI Gateway — Team QuantumCrew (HackBites 4.0).

Module Owner: QuantumCrew — API & Integration Lead.

Exposes REST endpoints for Zero-Retention Prescription Scanning, Dosage-Locked
Salt Search, Haversine Kendra Geo-Routing & Auto-Rerouting, 15-Minute Strip
Reservation Holds, District Nodal Officer DoS Alerts & Transfers, POS Sync
Simulation, Round 1 Feedback Changelog, and Stage A/B Impact Projections.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.matcher_engine import (
    DEFAULT_LAT,
    DEFAULT_LNG,
    decode_prescription_lines,
    load_seed_data,
    locate_and_reroute_kendras,
    match_medicine_query,
)
from backend.nodal_analytics import (
    ROUND1_FEEDBACK_AUDIT,
    compute_impact_metrics,
    compute_nodal_dashboard,
    execute_inter_kendra_transfer,
    reserve_kendra_strips,
    reset_live_state,
    simulate_pos_daily_sync,
)
from backend.privacy_ocr import (
    SAMPLE_PRESETS,
    extract_prescription_in_memory,
    redact_pii_in_ram,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
ATTRIBUTION_PATH = ROOT_DIR / "TECH_AND_ATTRIBUTION.md"

app = FastAPI(
    title="AushadhiSetu API — Team QuantumCrew",
    description="Zero-Retention Generic Prescription Decoder & Predictive PMBJP Stock Bridge",
    version="2.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ReserveItem(BaseModel):
    drug_code: str
    quantity: int = Field(default=1, ge=1, le=20)


class ReserveRequest(BaseModel):
    kendra_id: str
    items: Optional[List[ReserveItem]] = None
    drug_codes: Optional[List[str]] = None
    lat: float = DEFAULT_LAT
    lng: float = DEFAULT_LNG


class TransferRequest(BaseModel):
    source_kendra_id: str
    target_kendra_id: str
    drug_code: str
    quantity: int = Field(gt=0, le=500)


class PosSyncRequest(BaseModel):
    csv_text: Optional[str] = None


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {"status": "ok", "service": "AushadhiSetu", "team": "QuantumCrew"}


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/api/medicines")
def list_medicines() -> Dict[str, Any]:
    return {"medicines": load_seed_data()["medicines"]}


@app.get("/api/presets")
def list_presets() -> Dict[str, Any]:
    return {"presets": SAMPLE_PRESETS}


@app.post("/api/scan-prescription")
async def scan_prescription(request: Request) -> Dict[str, Any]:
    """
    Accept multipart/form-data (file upload, text, or preset) or application/json.
    Processes image/text strictly in RAM (`io.BytesIO`), redacts PII first,
    runs Dosage-Locked Salt Matching, and returns Haversine-sorted Kendras.
    """
    content_type = request.headers.get("content-type", "").lower()
    raw_text = ""
    ocr_engine = "text-input-ram"
    preset_key = ""
    lat = DEFAULT_LAT
    lng = DEFAULT_LNG
    use_sample = False

    if "application/json" in content_type:
        payload = await request.json()
        raw_text = str(payload.get("text") or "")
        preset_key = str(payload.get("preset") or "")
        use_sample = bool(payload.get("use_sample", False))
        lat = float(payload.get("lat", DEFAULT_LAT))
        lng = float(payload.get("lng", DEFAULT_LNG))
    else:
        form = await request.form()
        uploaded = form.get("file")
        raw_text = str(form.get("text") or "")
        preset_key = str(form.get("preset") or "")
        use_sample = str(form.get("use_sample") or "").lower() in {"1", "true", "yes"}
        lat = float(form.get("lat") or DEFAULT_LAT)
        lng = float(form.get("lng") or DEFAULT_LNG)

        if uploaded is not None and hasattr(uploaded, "read"):
            file_bytes = await uploaded.read()
            if file_bytes:
                raw_text, ocr_engine = extract_prescription_in_memory(
                    file_bytes, getattr(uploaded, "filename", "upload.png") or "upload.png"
                )
            del file_bytes

    if preset_key in SAMPLE_PRESETS:
        raw_text = SAMPLE_PRESETS[preset_key]["text"]
        ocr_engine = f"preset-{preset_key}-ram"
    elif use_sample or not raw_text.strip():
        raw_text = SAMPLE_PRESETS["reroute"]["text"]
        ocr_engine = "preset-reroute-ram"

    privacy = redact_pii_in_ram(raw_text)
    del raw_text

    match_result = decode_prescription_lines(privacy["scrubbed_text"])
    drug_codes = [m["drug_code"] for m in match_result["matched_medicines"]]
    kendra_availability = locate_and_reroute_kendras(drug_codes, lat=lat, lng=lng)

    return {
        "ocr_engine": ocr_engine,
        "privacy": privacy,
        "match_result": match_result,
        "kendra_availability": kendra_availability,
    }


@app.get("/api/search")
def search_medicine(
    q: str = Query(..., min_length=1, description="Medicine brand or salt query"),
    lat: float = Query(DEFAULT_LAT),
    lng: float = Query(DEFAULT_LNG),
) -> Dict[str, Any]:
    """Single-medicine Dosage-Locked search + live nearby Kendra stock."""
    match = match_medicine_query(q)
    if not match:
        return {
            "found": False,
            "query": q,
            "dosage_lock_blocked": True,
            "message": (
                f"No dosage-locked Jan Aushadhi match found for '{q}'. "
                "Verify exact strength (e.g., 40mg, 1mg + 500mg, 650mg)."
            ),
            "kendra_availability": locate_and_reroute_kendras([], lat=lat, lng=lng),
        }

    return {
        "found": True,
        "query": q,
        "match": match,
        "kendra_availability": locate_and_reroute_kendras(
            [match["drug_code"]], lat=lat, lng=lng
        ),
    }


@app.get("/api/kendras")
def get_kendras(
    drug_codes: Optional[str] = Query(default=None),
    lat: float = Query(DEFAULT_LAT),
    lng: float = Query(DEFAULT_LNG),
) -> Dict[str, Any]:
    codes = (
        [c.strip() for c in drug_codes.split(",") if c.strip()]
        if drug_codes
        else None
    )
    return locate_and_reroute_kendras(codes, lat=lat, lng=lng)


@app.post("/api/reserve")
def reserve_strips_endpoint(req: ReserveRequest) -> Dict[str, Any]:
    items_payload: List[Dict[str, Any]] = []
    if req.items:
        items_payload = [item.model_dump() for item in req.items]
    elif req.drug_codes:
        items_payload = [{"drug_code": c, "quantity": 1} for c in req.drug_codes]

    try:
        reservation = reserve_kendra_strips(req.kendra_id, items_payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    codes = [i["drug_code"] for i in items_payload]
    return {
        "reservation": reservation,
        "kendra_availability": locate_and_reroute_kendras(
            codes, lat=req.lat, lng=req.lng
        ),
    }


@app.get("/api/nodal/dashboard")
def nodal_dashboard() -> Dict[str, Any]:
    return compute_nodal_dashboard()


@app.post("/api/nodal/transfer")
def nodal_transfer(req: TransferRequest) -> Dict[str, Any]:
    try:
        transfer = execute_inter_kendra_transfer(
            source_kendra_id=req.source_kendra_id,
            target_kendra_id=req.target_kendra_id,
            drug_code=req.drug_code,
            quantity=req.quantity,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "transfer": transfer,
        "dashboard": compute_nodal_dashboard(),
    }


@app.post("/api/nodal/pos-sync")
async def nodal_pos_sync(request: Request) -> Dict[str, Any]:
    """Trigger simulated PMBI POS end-of-day dispensing batch (JSON or CSV upload)."""
    content_type = request.headers.get("content-type", "").lower()
    csv_text: Optional[str] = None
    if "application/json" in content_type:
        body = await request.json()
        csv_text = body.get("csv_text")
    elif "multipart/form-data" in content_type:
        form = await request.form()
        uploaded = form.get("file")
        if uploaded is not None and hasattr(uploaded, "read"):
            raw = await uploaded.read()
            csv_text = raw.decode("utf-8", errors="ignore")
            del raw
        elif form.get("csv_text"):
            csv_text = str(form.get("csv_text"))

    sync_result = simulate_pos_daily_sync(csv_text)
    return {
        "sync": sync_result,
        "dashboard": compute_nodal_dashboard(),
    }


@app.get("/api/impact-metrics")
def impact_metrics(
    kendras: int = Query(default=8, ge=1, le=25000)
) -> Dict[str, Any]:
    return compute_impact_metrics(kendras)


@app.get("/api/feedback-log")
def feedback_log() -> Dict[str, Any]:
    return {
        "team": "QuantumCrew",
        "round": "HackBites 4.0 — Round 2 + Stage A/B",
        "total_items": len(ROUND1_FEEDBACK_AUDIT),
        "implemented_count": len(ROUND1_FEEDBACK_AUDIT),
        "items": ROUND1_FEEDBACK_AUDIT,
    }


@app.get("/api/tech-attribution")
def tech_attribution() -> Dict[str, Any]:
    if not ATTRIBUTION_PATH.exists():
        return {"content": "# TECH_AND_ATTRIBUTION.md not found."}
    return {"content": ATTRIBUTION_PATH.read_text(encoding="utf-8")}


@app.post("/api/demo-reset")
def demo_reset() -> Dict[str, Any]:
    return reset_live_state()


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
@app.get("/index.html")
@app.get("/frontend/index.html")
def serve_spa() -> FileResponse:
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return JSONResponse(
            status_code=404, content={"detail": "frontend/index.html not found"}
        )
    return FileResponse(str(index_path))

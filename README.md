# AushadhiSetu — Team QuantumCrew (HackBites 4.0)

**AushadhiSetu** is a two-sided **Citizen & Government Public Pharmacy Bridge** built under the **Connectivity + Health** themes for HackBites 4.0.

## Architecture & Module Ownership
1. `backend/privacy_ocr.py` — **Zero-Retention RAM OCR & PII Redactor**: Processes prescription images/PDFs strictly inside `io.BytesIO` / zeroed `bytearray` buffers, redacts Patient Name, Age, Phone, and Doctor IDs via regex, and returns `"RAM_PURGED": True` + verification timestamp.
2. `backend/matcher_engine.py` — **Dosage-Locked Safety Engine & Haversine Auto-Rerouter**: Extracts deterministic strength+unit tokens (`40mg`, `1mg`, `500mg`, `650mg`) *before* RapidFuzz matching so `1mg` is never confused with `2mg`, calculates monthly & annual household savings, and auto-reroutes around low/zero-stock Kendras.
3. `backend/nodal_analytics.py` — **District Nodal Analytics, Transfers & Impact Engine**: Computes `DoS = current_stock / daily_velocity` across 8 Bengaluru Kendras, recommends surplus donors, executes atomic live JSON transfers, simulates PMBI POS end-of-day dispensing batches, handles 15-minute counter holds, and projects Stage A/B impact (`8 → 1,400+ → 20,500+ Kendras`).
4. `backend/main.py` & `frontend/index.html` — **FastAPI + Bilingual Tailwind/Chart.js SPA**: Instant **English / ಕನ್ನಡ** toggle, 3 tabs (Citizen Portal, District Nodal Officer, Impact & Scalability Simulator), and Round 1 Feedback Changelog modal.

## Quick Start

Install the dependencies:

```bash
python -m pip install -r requirements.txt
```

Run the app on all network interfaces:

```bash
python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

Using `python -m uvicorn` runs Uvicorn with the selected Python interpreter and
does not require the Python `Scripts` folder (where `uvicorn.exe` is installed)
to be on Windows `PATH`. `run.py` starts the same app on `0.0.0.0:8000`.

Open **http://127.0.0.1:8000** locally. To access it externally, use VS Code
Port Forwarding for port 8000 or connect from another device using the host
computer's network address and port 8000; firewall rules may also need to allow
the connection.

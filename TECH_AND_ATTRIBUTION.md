# AushadhiSetu — Technology Stack & Attribution

**Team:** QuantumCrew  
**Event:** HackBites 4.0 (24-Hour Hackathon — Connectivity + Health)  
**Architecture:** Two-Sided Citizen & Government Public Pharmacy Bridge

---

## 1. Open-Source Libraries & Frameworks

| Component | Library / Tool | License | Role in AushadhiSetu |
| :--- | :--- | :--- | :--- |
| **Backend API** | **FastAPI** | MIT | Async REST API framework powering `/api/scan-prescription`, `/api/search`, `/api/kendras`, `/api/reserve`, `/api/nodal/dashboard`, `/api/nodal/transfer`, `/api/nodal/pos-sync`, and `/api/impact-metrics`. |
| **ASGI Server** | **Uvicorn** | BSD-3-Clause | High-performance ASGI server hosting both the API and static SPA on port `8000`. |
| **Dosage-Locked Fuzzy Engine** | **RapidFuzz** | MIT | High-speed string similarity (`WRatio`) restricted strictly to dosage-locked generic salt candidates. |
| **In-Memory Document Intake** | **Pillow (PIL)** & **PyMuPDF (`pymupdf`)** | HPND / AGPL | Reads uploaded prescription images and PDFs strictly inside RAM (`io.BytesIO` / mutable `bytearray`) with zero disk persistence. |
| **OCR Engine (Optional Local Binary)** | **pytesseract** | Apache-2.0 | Executes local Tesseract OCR on in-memory images when installed, with deterministic in-memory fallback when Tesseract binary is absent. |
| **Data Validation** | **Pydantic** | MIT | Strict schema validation for reservations, transfers, and POS sync requests. |
| **Frontend Styling & Charts** | **Tailwind CSS (CDN)** & **Chart.js (CDN)** | MIT | Zero-bundler responsive medical-tech UI (`#0B192C` Navy, `#00B4D8` Teal, `#10B981` Emerald) with live savings, DoS health, and scalability charts. |

---

## 2. Public PMBJP Reference Data
- **Pradhan Mantri Bhartiya Janaushadhi Pariyojana (PMBJP)** public product catalog & MRP benchmarks used to seed `data/pmbjp_seed.json` (16 chronic & acute medicines comparing branded retail MRP vs. Jan Aushadhi MRP).
- **8 Real Bengaluru Jan Aushadhi Kendra Coordinates** centered around Rajarajeshwari Nagar (`12.9156, 77.5186`), Kengeri Satellite Town, Vijayanagar, Jayanagar 4th Block, Banashankari, Malleshwaram, Indiranagar, and Electronic City.

---

## 3. QuantumCrew 4-Member Module Ownership

| Team Member Role | Owned Module | Jury Talking Points |
| :--- | :--- | :--- |
| **1. Privacy & Ingestion Lead** | `backend/privacy_ocr.py` | `io.BytesIO` + mutable `bytearray` zeroing, deterministic regex PII redaction (`[PATIENT NAME REDACTED]`, `[PHONE REDACTED]`, `[AGE REDACTED]`, `[DOCTOR ID REDACTED]`), `RAM_PURGED: True`, and verification timestamp. |
| **2. Clinical Safety & Geo Lead** | `backend/matcher_engine.py` | Deterministic `strength+unit` regex extraction *before* RapidFuzz so `1mg` never matches `2mg`, household savings math, Haversine distance sorting, and automatic stockout rerouting. |
| **3. Supply Chain & Analytics Lead** | `backend/nodal_analytics.py` | `DoS = current_stock / daily_velocity`, Red/Amber/Green risk matrix, optimal surplus donor pairing, atomic live JSON transfers, 15-min counter holds, PMBI POS sync simulator, and Stage A/B impact modeling. |
| **4. API & Bilingual Frontend Lead** | `backend/main.py` & `frontend/index.html` | FastAPI orchestration, instant English / ಕನ್ನಡ (Kannada) toggle, Chart.js visualizations, and Round 1 Feedback Changelog drawer. |

---

## 4. AI Coding Assistance Attribution
- AI coding assistance was used during the HackBites 4.0 sprint to accelerate FastAPI endpoint boilerplate, regex PII scrubbing rules, Kannada UI translations, and Chart.js / Tailwind layout scaffolding.
- All clinical safety guardrails (**Zero-Retention RAM Purge**, **Dosage-Locked Salt Matching**, **15-Minute Counter Hold**, and **DoS Redistribution Logic**) were designed, validated, and verified by **Team QuantumCrew**.

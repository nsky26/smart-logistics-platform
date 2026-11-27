# Agent 1: Shipment Understanding Agent (Rural Indian SMB Logistics MVP)

Monorepo containing:
- `backend/`: Python 3.11+ FastAPI + LangGraph/ReAct bounded tool-calling agent + Pydantic v2 + SQLAlchemy (SQLite + Haversine by default, PostgreSQL/PostGIS ready).
- `mobile/`: React Native (Expo + TypeScript) app with hybrid Chat/Voice + Quick Form intake, GPS pickup capture, offline draft queue, and first-mile landmark selection.

## Quick Start

### 1. Backend (`backend/`)
```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

Run backend tests:
```powershell
backend\.venv\Scripts\pytest backend\tests -v
```

### 2. Mobile (`mobile/`)
```powershell
cd mobile
npm install
npm run typecheck
npx expo start
```

Set `EXPO_PUBLIC_API_URL=http://<YOUR_LAN_IP>:8000` when testing on a physical device.

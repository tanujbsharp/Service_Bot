# CLAUDE.MD — ServiceBot AI Multi-Agent Build System

## Project Overview

ServiceBot AI is a multimodal, knowledge-base-driven chatbot for technical service desks. Users upload service manuals (PDF/DOCX with images), then query via text and/or images to receive structured troubleshooting trees and step-by-step repair procedures with source citations.

**Tech Stack:** Angular 17+ (frontend) | Python Django + DRF (backend) | Django Channels (WebSocket) | AWS Bedrock Claude 3.5 Sonnet (LLM) | FAISS (vector search) | SQLite (metadata) | LocalStorage (chat persistence)

---

## Architecture: Three Agents

This project uses an autonomous build pipeline with three specialized agents:

| Agent | Role | Prompt File |
|-------|------|-------------|
| **Orchestrator** | Pipeline controller. Tracks dependencies, dispatches work, manages build-validate loop. | `orchestrator.md` |
| **Builder** | Writes code. Receives one build step at a time, produces working outputs. | `builder.md` |
| **Validator** | Tests code. Runs all test cases for a step, reports pass/fail with evidence. | `validator.md` |

### Execution Flow
```
Orchestrator checks dependencies
    → dispatches step to Builder
        → Builder writes code, reports complete
    → dispatches step to Validator
        → Validator runs all test cases, reports results
    → IF pass: Orchestrator marks step complete, dispatches next eligible step(s)
    → IF fail: Orchestrator sends failure details back to Builder for fix
    → LOOP until all 13 steps pass
```

---

## Key Reference Documents

| Document | Location | Purpose |
|----------|----------|---------|
| Build Plan | `docs/ServiceBot_Build_Plan.docx` | 13 compartmentalized build steps with specs, outputs, gates |
| Test Cases | `docs/ServiceBot_Test_Cases.docx` | 140+ positive/negative test cases per step |
| FSD v2.0 | `docs/ServiceBot_AI_Architecture_FSD_v2.docx` | Full functional spec, API schemas, data models, UI/UX spec |
| KB Test Doc | `test_data/ThinkPad_T14_Gen4_Service_Manual.docx` | Sample knowledge base for testing |
| Test Images | `test_data/images/01_wont_turn_on.png ... 12_beep_code_startup.png` | 12 test query images |

---

## Environment Setup

### Prerequisites
- Python 3.11+
- Node.js 18+ / npm 9+
- Angular CLI 17+ (`npm install -g @angular/cli`)
- AWS account with Bedrock access (Claude 3.5 Sonnet enabled in your region)

### Environment Variables (backend/.env)
```env
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=your-access-key
AWS_SECRET_ACCESS_KEY=your-secret-key
BEDROCK_MODEL_ID=anthropic.claude-3-5-sonnet-20241022-v2:0
USE_LLM=1
```

Set `USE_LLM=0` for development/testing without AWS costs (uses mock responses and TF-IDF fallback).

### Project Structure (target)
```
servicebot/
├── backend/
│   ├── manage.py                # Django management script
│   ├── servicebot/              # Django project settings
│   │   ├── settings.py          # Django settings + .env loader
│   │   ├── urls.py              # Root URL config
│   │   ├── wsgi.py
│   │   └── asgi.py              # ASGI config for Django Channels
│   ├── api/                     # Django app
│   │   ├── models.py            # Django ORM models
│   │   ├── urls.py              # API URL routes
│   │   ├── consumers.py         # WebSocket consumer (Channels)
│   │   ├── routing.py           # WebSocket URL routing
│   │   └── views/
│   │       ├── kb.py            # Knowledge base endpoints
│   │       ├── chat.py          # Chat + RAG endpoints
│   │       └── viewer.py        # Document viewer endpoints
│   ├── services/
│   │   ├── doc_processor.py     # PDF/DOCX text + image extraction
│   │   ├── chunker.py           # Text chunking with positional metadata
│   │   ├── embedder.py          # Bedrock Titan embeddings
│   │   ├── vector_store.py      # FAISS index management
│   │   └── llm.py               # Bedrock Claude invocation
│   ├── uploads/                 # Uploaded KBs, images, indexes
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .env
├── frontend/
│   ├── src/app/
│   │   ├── app.component.ts     # Shell (sidebar + router-outlet + prompt bar)
│   │   ├── app.routes.ts        # Routing config
│   │   ├── pages/
│   │   │   ├── chat/            # Main chat page
│   │   │   └── viewer/          # Document viewer page
│   │   ├── components/
│   │   │   ├── sidebar/         # Conversation list sidebar
│   │   │   ├── prompt-bar/      # Input with image paste/drop
│   │   │   ├── message-bubble/  # Chat message rendering
│   │   │   ├── troubleshoot-tree/
│   │   │   ├── response-tree/
│   │   │   ├── citation-chips/
│   │   │   └── typing-indicator/
│   │   ├── services/
│   │   │   ├── chat.service.ts
│   │   │   ├── kb.service.ts
│   │   │   └── persistence.service.ts
│   │   └── models/
│   │       └── interfaces.ts    # TypeScript interfaces
│   ├── angular.json
│   ├── proxy.conf.json
│   └── package.json
├── test_data/
│   ├── ThinkPad_T14_Gen4_Service_Manual.docx
│   └── images/
│       ├── 01_wont_turn_on.png
│       └── ... (12 test images)
├── docs/
│   ├── ServiceBot_Build_Plan.docx
│   ├── ServiceBot_Test_Cases.docx
│   └── ServiceBot_AI_Architecture_FSD_v2.docx
├── builder.md
├── validator.md
├── orchestrator.md
└── claude.md (this file)
```

---

## Build Phases (Parallelization)

| Phase | Steps | Can Run In Parallel |
|-------|-------|-------------------|
| 1 | Step 1 (Backend) + Step 2 (Frontend) | ✅ Yes |
| 2 | Step 3 (Ingestion) + Step 4 (Chat UI) | ✅ Yes |
| 3 | Step 5 (Vector) + Step 6 (Prompt Bar) | ✅ Yes |
| 4 | Step 7 (LLM Integration) | ❌ Solo — central integration |
| 5 | Step 8 (Trees) + Step 9 (Citations) | ✅ Yes |
| 6 | Step 10 (Persistence) + Step 11 (Sidebar) | Sequential (11 depends on 10) |
| 7 | Step 12 (Document Viewer) | ❌ Solo |
| 8 | Step 13 (Polish) | ❌ Solo — requires all prior steps |

---

## Critical Design Decisions

1. **LocalStorage, not cookies/IndexedDB.** Chat persistence uses LocalStorage with a 5MB budget. Schema uses `sb_` prefix keys.

2. **PDF.js for document viewer.** Not iframe embedding. Full control over page navigation, zoom, and text highlight overlay.

3. **Streaming via WebSocket.** Not SSE. WebSocket at `/api/v1/chat/stream` for bidirectional communication and token-by-token streaming.

4. **FAISS for dev, ChromaDB for prod.** In development (this build), use FAISS with on-disk persistence. The architecture supports swapping to ChromaDB later.

5. **SQLite for dev, PostgreSQL for prod.** Same swap strategy. Django ORM abstracts the difference.

6. **No auth in v1 build.** Authentication is not in scope for this build pipeline. All endpoints are open. Auth is a post-build enhancement.

7. **USE_LLM=0 mock path.** Every Bedrock-touching feature has a mock fallback. This is critical for CI/CD and for testing without AWS spend.

---

## How to Run (After All Steps Complete)

```bash
# Terminal 1: Backend
cd backend
pip install -r requirements.txt
cp .env.example .env  # fill in AWS credentials
python manage.py migrate
python manage.py runserver 8000

# Terminal 2: Frontend
cd frontend
npm install
ng serve --proxy-config proxy.conf.json

# Open: http://localhost:4200
```

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Bedrock access denied | Check IAM permissions: `bedrock:InvokeModel`, `bedrock:InvokeModelWithResponseStream` |
| CORS errors | Backend CORS must allow `http://localhost:4200` |
| FAISS not found | `pip install faiss-cpu` (not faiss-gpu unless you have CUDA) |
| Angular proxy not working | Ensure `proxy.conf.json` is referenced in `angular.json` serve target |
| LibreOffice not found | Install: `apt-get install libreoffice-common` or skip DOCX→PDF preview |
| USE_LLM=0 not working | Check `servicebot/settings.py` loads `USE_LLM` as int, defaulting to 1 |
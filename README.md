# CodeSage AI — Multi-Agent RAG Code Review Platform

CodeSage AI is an automated code review platform that analyzes source code across **9 programming and markup languages** (**Python, Java, JavaScript, TypeScript, C, C++, HTML, CSS, and SQL**). It identifies security vulnerabilities, correctness bugs, and maintainability issues, grounds findings in curated coding guidelines via **Retrieval-Augmented Generation (RAG)**, and displays side-by-side suggested fix diffs.

---

## Key Features

- **Single & Three-Agent Review Modes**: Switch between a single Gemini reviewer or a **Multi-Agent Review** that runs three independent specialists concurrently via `asyncio.gather()`:
  - **Security Reviewer**: Injection flaws, hardcoded secrets, unsafe APIs, and auth/input vulnerabilities (`security`).
  - **Bug Detection Reviewer**: Logic errors, boundary failures, null/empty input handling, and runtime exceptions (`correctness`).
  - **Code Quality Reviewer**: Naming clarity, complexity, duplicated logic, and language conventions (`maintainability`, `style`).
- **Role-Specific RAG Grounding**: Uses persistent **ChromaDB** with local `all-MiniLM-L6-v2` embeddings over **11 curated guideline documents (74 chunks)** and role-tailored semantic queries (`query_for_agent`) without fabricating citations.
- **Aggregation & Partial-Failure Resilience**: Normalizes findings with agent attribution (`agent`, `contributing_agents`), conservatively merges genuine duplicates without collapsing distinct issues on the same line, and returns partial results if individual agents fail or time out.
- **Strict Validation & Safety Boundaries**: Isolates submitted code and guidelines inside untrusted-data prompt tags, validates all LLM responses with **Pydantic v2**, marks AI findings as `unverified`, enforces a 32 KB payload limit, and never executes user code on the server.
- **MongoDB Persistence & History**: Stores review results, agent statuses, and 500-character snippets in MongoDB (`reviews` collection) with paginated history and detail views (`/reviews/:id`).

---

## Architecture

```text
┌──────────────────────────────────────────────────────────────────────────┐
│  React 18 + TypeScript + Vite + Tailwind CSS + Monaco Editor             │
│  Landing  │  Workspace (Single / Multi-Agent)  │  History  │  Detail     │
└───────────────────────────────────┬──────────────────────────────────────┘
                                    │ HTTP / JSON (CORS-restricted)
                                    ▼
┌──────────────────────────────────────────────────────────────────────────┐
│  FastAPI Backend (Python 3.11+)                                          │
│                                                                          │
│  API Routers ──▶ ReviewOrchestrator (single | multi_agent)               │
│                          │                                               │
│         ┌────────────────┴────────────────┐                              │
│         ▼                                 ▼                              │
│  MultiAgentReviewOrchestrator      RetrievalService (RAG)                │
│   ├─ SecurityReviewer              └─ ChromaDB + all-MiniLM-L6-v2        │
│   ├─ BugDetectionReviewer                                                │
│   └─ CodeQualityReviewer                                                 │
│         │ (3 concurrent GeminiProvider calls)                            │
│         ▼                                                                │
│  ReviewResultAggregator ──▶ ReviewRepository (MongoDB)                   │
└──────────────────────────────────────────────────────────────────────────┘
```

### Multi-Agent Request Flow
1. **Submit & Validate**: User submits code, language, optional context, and `review_mode` (`single` or `multi_agent`) to `POST /api/v1/reviews`.
2. **Role-Specific RAG Lookup**: `MultiAgentReviewOrchestrator` retrieves relevant guideline chunks concurrently for each reviewer role.
3. **Concurrent Gemini Analysis**: All three reviewers execute in parallel via `asyncio.gather()` + `asyncio.to_thread()`, making three independent Gemini calls with role-specific prompts and timeouts.
4. **Aggregate & Persist**: `ReviewResultAggregator` validates categories, deduplicates overlapping findings, sorts by severity (`critical` → `info`), and saves the result to MongoDB.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 18, TypeScript, Vite, Tailwind CSS, Monaco Editor, Lucide React |
| **Backend** | Python 3.11+, FastAPI, Uvicorn, Pydantic v2 |
| **LLM & RAG** | Google Gemini API (`google-generativeai`), LangChain, ChromaDB, `all-MiniLM-L6-v2` |
| **Database** | MongoDB (PyMongo) |
| **Testing & DevOps** | Pytest, Vitest, React Testing Library, Docker, Docker Compose, Nginx |

---

## Quick Start

### 1. Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env          # Add GEMINI_API_KEY
python -m app.rag.ingest             # Index 11 guidelines (74 chunks)
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm.cmd install
npm.cmd run dev                      # http://localhost:5173
```

### 3. Docker Compose (Optional)
```bash
cp .env.example .env                 # Add GEMINI_API_KEY
docker compose up --build -d         # Frontend: http://localhost | API: http://localhost:8000/docs
```

---

## Tests

- **Backend (Pytest)**: `187 passed` (`python -m pytest tests/ -v`, external LLM/DB calls mocked)
- **Frontend (Vitest)**: `38 passed` across 5 suites (`npm.cmd test -- --run`)

---

## License

MIT License

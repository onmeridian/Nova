<<<<<<< HEAD
<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="frontend/docs/brand/pixel-logos-on-dark.svg">
  <img src="frontend/docs/brand/pixel-logos-on-light.svg" alt="Nova and Meridian" width="558">
</picture>
=======
```text
     █                                   ▄▄    ▄▄
  ▀▄ █ ▄▀    ▄  ▄  ▄▄  ▄   ▄  ▄▄        ████  ████    ▄   ▄ ▄▄▄ ▄▄▄  ▄ ▄▄▄  ▄  ▄▄  ▄  ▄
▄▄▄▄███▄▄▄▄  █▀▄█ █  █ █   █ █▄▄█        ████  ████   █▀▄▀█ █▄  █▄▄▀ █ █  █ █ █▄▄█ █▀▄█
   ▄▀█▀▄     █  █ ▀▄▄▀  ▀▄▀  █  █     ▄█▄ ████  ████  █   █ █▄▄ █ ▀▄ █ █▄▄▀ █ █  █ █  █
  ▀  █  ▀                             ▀█▀  ▀▀    ▀▀
     ▀
```

<div align="center">
>>>>>>> origin/main

### An agentic AI platform you can run on your own machine and build on.

![Python](https://img.shields.io/badge/Python-3.12-6a4bff?style=flat-square)
![FastAPI](https://img.shields.io/badge/API-FastAPI-6a4bff?style=flat-square)
![React](https://img.shields.io/badge/React-19-6a4bff?style=flat-square)
![Vite](https://img.shields.io/badge/Vite-8-6a4bff?style=flat-square)
![MongoDB](https://img.shields.io/badge/Database-MongoDB-6a4bff?style=flat-square)
![Ollama](https://img.shields.io/badge/Local_models-Ollama-6a4bff?style=flat-square)

**[Quick start](#quick-start)** ·
**[Features](#features)** ·
**[How it works](#how-it-works)** ·
**[Configuration](#configuration)** ·
**[Documentation](#documentation)**

</div>

---

## Features

| Feature | What you can do |
|---|---|
| **Agent builder** | Describe the agent you want in plain language, then edit and run it |
| **Prebuilt agents** | Call audit, compliance, legal, recruitment, invoice finance, data insights and more |
| **Your choice of model** | Local models through Ollama, or your own OpenAI, Azure OpenAI, Anthropic or OpenAI-compatible key |
| **Tools and MCP** | Built-in tools and external MCP servers, managed through a governed catalog |
| **Human approval** | Review an agent's plan before it runs |
| **Files and memory** | Upload documents, extract their content and give agents searchable memory |
| **Artifacts** | Save, view and share what your agents create |

## Quick start

### 1. Install what you need

- **Python 3.12**
- **Node.js 24**
- **MongoDB** on `localhost:27017`: install [MongoDB Community Server](https://www.mongodb.com/try/download/community), or run it with Docker:

  ```bash
  docker run -d --name nova-mongo -p 127.0.0.1:27017:27017 mongo:8
  ```

- **A model**: install [Ollama](https://ollama.com) and pull one, or add your own API key inside the app later:

  ```bash
  ollama pull llama3.1
  ```

### 2. Start the backend

<details open>
<summary><b>Windows (PowerShell)</b></summary>

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\make_env.py
.venv\Scripts\python run.py --reload
```

</details>

<details>
<summary><b>macOS or Linux</b></summary>

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/make_env.py
.venv/bin/python run.py --reload
```

</details>

`make_env.py` creates `backend/.env` with fresh secrets. It never changes an existing one.

### 3. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

### 4. Open Nova

| Service | URL |
|---|---|
| **Web app** | http://localhost:5173 |
| **API** | http://127.0.0.1:5000 |
| **API docs** | http://127.0.0.1:5000/docs |

Register an account to get started. Accounts live in your local database.

> [!NOTE]
> The first run and the first file upload can take a few minutes because local models are downloaded once.

## How it works

Custom agent requests go through an orchestration workflow with these main stages:

```mermaid
flowchart LR
    U([You]) --> S[Shield]
    S --> P[Planner]
    P --> C[Compiler]
    C --> E[Execute]
    E --> V[Validator]
    V --> F[Safety]
    F --> R([Answer])

    classDef nova fill:#6a4bff,stroke:#0b0b0d,color:#ffffff
    class S,P,C,E,V,F nova
```

## Project structure

```text
Nova/
├── backend/                  Python (FastAPI) API, agents and tools
│   ├── nova/
│   │   ├── agents/           Custom agents
│   │   ├── orchestration/    The agent workflow
│   │   ├── prebuilt_agents/  Ready-made business agents
│   │   ├── tools/            Tool catalog, MCP and built-in tools
│   │   ├── llm/              Model providers
│   │   └── security/         Guardrails and safety checks
│   ├── docs/                 Technical documentation
│   └── tests/
└── frontend/                 React (Vite) web app
    ├── src/
    ├── docs/                 Design system and brand assets
    └── tests/
```

## Configuration

Settings live in `backend/.env`. The defaults work locally without an Azure account.

| Setting | Default | Purpose |
|---|---|---|
| `MONGODB_URI` | `mongodb://localhost:27017` | Database connection |
| `LLM_PROVIDER` | `ollama` | Default model provider |
| `OLLAMA_MODEL` | `llama3.1` | Default local model |
| `LOCAL_STORAGE_DIR` | `.storage` | Where uploaded files are saved |

See [`backend/.env.example`](backend/.env.example) for the full list.

<details>
<summary><b>Features that need a cloud key</b></summary>

<br>

These stay off until you add their keys to `backend/.env`:

- Speech, vision, document and language services
- Cloud search, translation and content safety
- Azure AI Foundry agents
- Microsoft Teams and CRM connections

Password-reset email also needs an email service.

</details>

> [!IMPORTANT]
> Nova Code needs a desktop app that is not part of this edition, so it cannot connect to a folder.

## Run the tests

**Backend**

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

On macOS or Linux, use `.venv/bin/python -m pytest -q`.

**Frontend**

```bash
cd frontend
npm test
```

<<<<<<< HEAD
## Checks on GitHub

`.github/workflows/ci.yml` runs on every pull request and on every push to `main`. It
runs only what the change needs:

| You changed | What runs |
| --- | --- |
| One module, for example Nova Code or Agent Builder | that module's tests |
| Any backend file | also ruff on the changed lines, the layer rules and the smoke test |
| Any frontend file | also eslint and the production build |
| Shared code (settings, storage, dependencies) or a file no module lists | every module's tests on that side |
| Only documentation | nothing |

The modules, their files and their tests are listed in `.github/ci/modules.json`. A new
test file must be added there; the first CI job fails if one is missing. To see what a
branch would run:

```powershell
python .github/ci/select_modules.py --base origin/main
```

## Documentation

| Guide | What it covers |
|---|---|
| [Agent workflow](backend/docs/AGENT_WORKFLOW.md) | How an agent request runs |
| [Custom agent lifecycle](backend/docs/CUSTOM_AGENT_LIFECYCLE.md) | Creating and managing agents |
| [API reference](backend/docs/API_REFERENCE.md) | Backend endpoints |
| [Modules](backend/docs/MODULES.md) | What each backend module does |
| [Data model](backend/docs/DATA_MODEL.md) | What is stored in MongoDB |
| [Design system](frontend/docs/DESIGN_SYSTEM.md) | Frontend styles and brand |

=======
## Documentation

| Guide | What it covers |
|---|---|
| [Agent workflow](backend/docs/AGENT_WORKFLOW.md) | How an agent request runs |
| [Custom agent lifecycle](backend/docs/CUSTOM_AGENT_LIFECYCLE.md) | Creating and managing agents |
| [API reference](backend/docs/API_REFERENCE.md) | Backend endpoints |
| [Modules](backend/docs/MODULES.md) | What each backend module does |
| [Data model](backend/docs/DATA_MODEL.md) | What is stored in MongoDB |
| [Design system](frontend/docs/DESIGN_SYSTEM.md) | Frontend styles and brand |

>>>>>>> origin/main
---

<div align="center">

<sub><b>Nova</b> by <b>Meridian</b></sub>

</div>

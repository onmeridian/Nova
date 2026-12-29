# Nova

An agentic AI platform you can run on your own machine and build on.

| Folder | What it is |
|---|---|
| `backend/` | Python (FastAPI) API, agents and tools |
| `frontend/` | React (Vite) web app |

## You need

- Python 3.12
- Node.js 24
- MongoDB on `localhost:27017`: install [MongoDB Community Server](https://www.mongodb.com/try/download/community), or with Docker running:
  `docker run -d --name nova-mongo -p 127.0.0.1:27017:27017 mongo:8`
- A model: install [Ollama](https://ollama.com) and run `ollama pull llama3.1`, or add your own API key inside the app

## Start the backend

Windows (PowerShell):

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python scripts\make_env.py
.venv\Scripts\python run.py --reload
```

macOS or Linux:

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/make_env.py
.venv/bin/python run.py --reload
```

It runs at http://127.0.0.1:5000. API docs are at http://127.0.0.1:5000/docs.

## Start the frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 and register an account. Accounts live in your local database.

The first run and the first file upload are slow (a few minutes) because local
models are downloaded once.

## Run the tests

```powershell
cd backend
.venv\Scripts\python -m pytest -q
```

```powershell
cd frontend
npm test
```

## What needs a cloud key

Nova runs without any Azure account. Uploaded files are saved in `backend/.storage`.
These features stay off until you add their keys to `backend/.env`: speech, vision,
document and language services, cloud search, translation, content safety, Azure AI
Foundry agents, Microsoft Teams and CRM connections. Password-reset email is not
available without an email service.

Nova Code needs a desktop app that is not part of this edition, so it cannot connect to a folder.

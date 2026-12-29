"""Development launcher with an optional process-local Ollama override."""

import argparse
import os
import subprocess
from pathlib import Path

from dotenv import load_dotenv


def ensure_push_checks():
    """Turn on the pre-push hook (scripts/preflight.py) if this clone has it off.

    git never turns hooks on by itself after a clone, so this covers everyone
    who starts the server without having run setup-venv.ps1.
    """
    root = Path(__file__).resolve().parent
    if os.getenv("CI") or os.getenv("TF_BUILD") or not (root / ".git").exists():
        return
    try:
        current = subprocess.run(
            ["git", "config", "core.hooksPath"], cwd=root, capture_output=True, text=True
        ).stdout.strip()
        if current != ".githooks":
            subprocess.run(["git", "config", "core.hooksPath", ".githooks"], cwd=root, check=True)
            print("[Startup] Turned on the pre-push checks (scripts/preflight.py).", flush=True)
    except (OSError, subprocess.CalledProcessError):
        pass  # no git on PATH: the pipeline still runs every check


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", help="Installed Ollama model tag; selects Ollama")
    parser.add_argument("--reload", action="store_true", help="Development auto-reload")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args(argv)
    # Load .env before printing startup configuration or importing the app.
    load_dotenv()
    ensure_push_checks()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if args.model is not None:
        model = args.model.strip()
        if not model or any(character.isspace() for character in model):
            parser.error("--model must be a non-empty model tag without whitespace")
        # Apply before importing the FastAPI application so reload workers inherit it.
        # An explicit --model is an intentional Ollama override. Without it,
        # preserve LLM_PROVIDER from .env so Azure/OpenAI can be selected.
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["OLLAMA_MODEL"] = model

    active_provider = (os.getenv("LLM_PROVIDER") or "ollama").strip().lower()
    if active_provider in {"anthropic", "claude"}:
        model_or_dep = (
            os.getenv("ANTHROPIC_DEPLOYMENT_NAME")
            or os.getenv("AZURE_ANTHROPIC_DEPLOYMENT_NAME")
            or os.getenv("ANTHROPIC_MODEL")
            or "claude-opus-4-20250514"
        )
        print(
            f"[Startup] LLM_PROVIDER={active_provider} "
            f"ANTHROPIC_DEPLOYMENT_NAME={model_or_dep}",
            flush=True,
        )
    elif active_provider == "azure_openai":
        print(
            f"[Startup] LLM_PROVIDER={active_provider} "
            f"AZURE_OPENAI_DEPLOYMENT_NAME={os.getenv('AZURE_OPENAI_DEPLOYMENT_NAME', '')}",
            flush=True,
        )
    else:
        print(
            f"[Startup] LLM_PROVIDER={active_provider} "
            f"OLLAMA_MODEL={os.getenv('OLLAMA_MODEL', 'llama3.1')} "
            f"OLLAMA_BASE_URL={os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')}",
            flush=True,
        )

    import uvicorn

    uvicorn.run("main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()

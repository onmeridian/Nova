import os
import httpx
import logging
from typing import Any, Optional
from langchain_ollama import ChatOllama
from langchain_openai import AzureChatOpenAI
from nova.llm.context import current_model, own_model
from nova.llm.settings import (
    get_llm_provider as get_configured_llm_provider,
    get_azure_openai_settings,
    get_anthropic_settings,
)

logger = logging.getLogger(__name__)

class LLMFactory:
    """Centralized factory for the configured Ollama, Azure OpenAI, or Anthropic provider."""

    @staticmethod
    def get_llm(structured_class: Optional[Any] = None) -> Any:
        """
        Returns a LangChain LLM instance based on LLM_PROVIDER in .env.
        Args:
            structured_class: If provided, returns an LLM with_structured_output(structured_class).
        """
        provider = get_configured_llm_provider()

        own = own_model()
        # a person's endpoint must not be able to redirect the call (and the key) somewhere else
        no_redirects = {"http_client": httpx.Client(follow_redirects=False),
                        "http_async_client": httpx.AsyncClient(follow_redirects=False)} if own else {}

        if provider in ("openai", "openai_compatible"):
            from langchain_openai import ChatOpenAI

            model = current_model()
            llm = ChatOpenAI(model=model.name, api_key=model.api_key, base_url=model.endpoint,
                             timeout=300, max_retries=0, **no_redirects)
            return llm.with_structured_output(structured_class) if structured_class else llm

        if provider == "ollama":
            chosen = current_model()
            model_name = chosen.name if chosen else os.getenv("OLLAMA_MODEL", "llama3.1")
            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
            
            logger.info(f"Initializing Local Ollama LLM with model: {model_name}")
            llm = ChatOllama(
                model=model_name,
                base_url=base_url,
                temperature=0.3,
                format="json" if structured_class else "",
                num_predict=4096,
                # Force every possible timeout level to 10 minutes (600s)
                timeout=600,
                request_timeout=600.0,
                client_kwargs={
                    "timeout": 600.0
                }
            )
            
            if structured_class:
                # ChatOllama supports .with_structured_output() in recent versions
                # It uses JSON mode under the hood.
                return llm.with_structured_output(structured_class)
            return llm

        if provider == "azure_openai":
            cfg = get_azure_openai_settings()
            logger.info("Initializing Azure OpenAI LLM deployment: %s", cfg["deployment"])
            llm = AzureChatOpenAI(
                azure_endpoint=cfg["endpoint"],
                api_key=cfg["api_key"],
                api_version=cfg["api_version"],
                azure_deployment=cfg["deployment"],
                temperature=float(os.getenv("AZURE_OPENAI_TEMPERATURE", "0.3")),
                timeout=float(os.getenv("AZURE_OPENAI_TIMEOUT_SECONDS", "300")),
                max_retries=0,
                **no_redirects,
            )
            return llm.with_structured_output(structured_class) if structured_class else llm

        if provider == "anthropic":
            try:
                from langchain_anthropic import ChatAnthropic
            except ImportError as exc:
                raise RuntimeError(
                    "langchain-anthropic is required when LLM_PROVIDER=anthropic. "
                    "Install it with: pip install langchain-anthropic anthropic"
                ) from exc
            cfg = get_anthropic_settings()
            logger.info("Initializing Anthropic Claude LLM model: %s", cfg["model"])
            anthropic_kwargs = {
                "model": cfg["model"],
                "api_key": cfg["api_key"],
                "max_tokens": cfg["max_tokens"],
                "timeout": float(cfg["timeout"]),
                "max_retries": 0,
            }
            raw_temp = os.getenv("ANTHROPIC_TEMPERATURE", "").strip()
            if raw_temp:
                anthropic_kwargs["temperature"] = float(raw_temp)
            # always explicit: left out, the library reads ANTHROPIC_BASE_URL and would send
            # a person's own key to the company's endpoint
            anthropic_kwargs["base_url"] = cfg["base_url"] or "https://api.anthropic.com"
            llm = ChatAnthropic(**anthropic_kwargs)
            return llm.with_structured_output(structured_class) if structured_class else llm

        else:
            raise ValueError(f"Unsupported LLM_PROVIDER: {provider}")

# Global singleton or helper access
def get_llm_provider(structured_class: Optional[Any] = None):
    return LLMFactory.get_llm(structured_class)

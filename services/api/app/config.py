import os
from pathlib import Path


class Settings:
    database_url: str = os.environ.get(
        "DATABASE_URL", "postgresql://ca:ca@localhost:5433/ca_workbench"
    )
    auth_secret: str = os.environ.get("AUTH_SECRET", "dev-only-insecure-secret")
    storage_dir: Path = Path(os.environ.get("STORAGE_DIR", "/srv/storage"))
    app_env: str = os.environ.get("APP_ENV", "development")

    # ---- LLM ----
    # "ollama" keeps client data on this machine and costs nothing;
    # "anthropic" is more capable but sends data to a third party.
    llm_provider: str = os.environ.get("LLM_PROVIDER", "ollama").lower()
    llm_timeout: float = float(os.environ.get("LLM_TIMEOUT", "600"))

    ollama_url: str = os.environ.get("OLLAMA_URL", "http://ollama:11434").rstrip("/")
    ollama_model: str = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b-instruct")
    # Ollama's 2048 default silently truncates long documents. Raise it, but note
    # that context costs RAM - drop this if the host is memory-constrained.
    ollama_context: int = int(os.environ.get("OLLAMA_CONTEXT", "16384"))

    anthropic_api_key: str = os.environ.get("ANTHROPIC_API_KEY", "")
    claude_model: str = os.environ.get("CLAUDE_MODEL", "claude-sonnet-5")

    # ---- OCR ----
    ocr_enabled: bool = os.environ.get("OCR_ENABLED", "true").lower() == "true"
    ocr_dpi: int = int(os.environ.get("OCR_DPI", "200"))
    ocr_language: str = os.environ.get("OCR_LANGUAGE", "eng")
    ocr_max_pages: int = int(os.environ.get("OCR_MAX_PAGES", "30"))

    session_ttl_seconds: int = 60 * 60 * 12

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


settings = Settings()

"""Environment-based configuration. Every secret comes from the environment."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-only-insecure-secret-change-me-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: str = "development"  # development | test | production
    demo_mode: bool = True            # permits the simulated inference backend
    database_url: str = "sqlite+aiosqlite:///./gateway.db"
    redis_url: str = ""               # empty -> in-process fake (never in production)

    jwt_secret: str = DEV_SECRET
    api_key_pepper: str = DEV_SECRET
    audit_hmac_key: str = DEV_SECRET
    vault_key: str = ""               # Fernet key; generated per process in development
    jwt_ttl_minutes: int = 60

    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""

    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    max_request_bytes: int = 1_000_000
    max_upload_bytes: int = 1_000_000  # keep < 1 MiB: larger uploads spool to disk
    max_prompt_chars: int = 60_000
    metrics_token: str = ""

    spacy_model: str = "en_core_web_lg"  # sm is lighter but misses many names
    vault_ttl_seconds: int = 300
    inference_timeout_seconds: float = 120
    allowed_inference_hosts: str = ""  # extra private hostnames, comma separated

    llama_cpp_url: str = ""           # auto-registers a model when set
    llama_cpp_model_name: str = "local-model"
    vllm_url: str = ""
    vllm_model_name: str = ""
    otlp_endpoint: str = ""

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def check_production(self) -> None:
        """Fail closed: refuse to boot production with development defaults."""
        if not self.is_production:
            return
        problems = []
        for name in ("jwt_secret", "api_key_pepper", "audit_hmac_key"):
            value = getattr(self, name)
            if value == DEV_SECRET or len(value) < 32 or value.startswith("CHANGE_ME"):
                problems.append(f"{name.upper()} must be a unique random value of 32+ characters")
        if not self.vault_key or self.vault_key.startswith("CHANGE_ME"):
            problems.append("VAULT_KEY is required")
        if not self.redis_url:
            problems.append("REDIS_URL is required")
        if not self.database_url.startswith("postgresql"):
            problems.append("DATABASE_URL must be PostgreSQL")
        if "*" in self.cors_origins:
            problems.append("CORS_ORIGINS must not contain *")
        if self.demo_mode:
            problems.append("DEMO_MODE must be false")
        if not self.metrics_token:
            problems.append("METRICS_TOKEN is required")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()

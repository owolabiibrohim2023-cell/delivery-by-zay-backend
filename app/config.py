"""D3Z application configuration (pydantic-settings)."""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_name: str = "DBZ Logistics API"
    env: str = "development"
    secret_key: str = "change-me"

    # Database (PostgreSQL / Supabase; SQLite fallback for local dev only)
    database_url: str = "sqlite:///./d3z_dev.db"

    @field_validator("database_url", mode="before")
@classmethod
def _normalize_database_url(cls, value: str) -> str:
    if isinstance(value, str):
        if value.startswith("postgres://"):
            return value.replace(
                "postgres://",
                "postgresql+psycopg://",
                1
            )

        if value.startswith("postgresql://"):
            return value.replace(
                "postgresql://",
                "postgresql+psycopg://",
                1
            )

    return value

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Frontend base URL — used as the Paystack checkout callback origin
    # (customer is redirected back to {frontend_url}/dashboard/payments)
    frontend_url: str = "http://localhost:5173"

    # JWT
    jwt_secret_key: str = "change-me-too"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    reset_token_expire_minutes: int = 30

    # Email
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    email_from: str = "deliveredbyzay@gmail.com"

    # Payments (Paystack) — secret key NEVER leaves the server
    paystack_secret_key: str = ""
    paystack_public_key: str = ""
    payments_enabled: bool = False
    paystack_currency: str = "NGN"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

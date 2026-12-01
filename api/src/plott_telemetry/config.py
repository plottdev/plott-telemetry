from typing import Literal
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(hide_input_in_errors=True)

    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:54329/plott_telemetry"
    admin_api_token: str = ""
    cookie_secure: bool = True
    cors_origins: list[str] = []
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    port: int = 8000

    @field_validator("admin_api_token")
    @classmethod
    def validate_admin_api_token(cls, token: str) -> str:
        if token and len(token) < 32:
            raise ValueError("Admin API token must have at least 32 characters")
        return token

    @field_validator("cors_origins")
    @classmethod
    def validate_cors_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            url = urlsplit(origin)
            if (
                url.scheme not in {"http", "https"}
                or not url.hostname
                or url.username is not None
                or "*" in origin
                or any(char.isspace() for char in origin)
                or origin != f"{url.scheme}://{url.netloc}"
            ):
                raise ValueError("CORS origins must be explicit HTTP(S) origins")
        return origins

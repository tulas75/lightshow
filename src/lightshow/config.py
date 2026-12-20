"""Settings, read from the environment (prefix ``LIGHTSHOW_``) and an optional ``.env`` file."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LIGHTSHOW_", env_file=".env", extra="ignore")

    host: str = "127.0.0.1"
    port: int = 8000
    database_url: str = "sqlite:///./lightshow.db"

    # The single admin user. Login is disabled while the password hash is empty or the secret key
    # is shorter than 32 characters.
    admin_username: str = "admin"
    admin_password_hash: str = ""
    secret_key: SecretStr = SecretStr("")
    session_ttl_minutes: int = Field(default=720, ge=5, le=10080)
    cookie_secure: bool = False

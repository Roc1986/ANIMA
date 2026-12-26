from pydantic_settings import BaseSettings
import logging
import secrets
from typing import Optional

# Published in the repository, so anyone could forge sessions with them.
PUBLIC_SECRET_KEYS = {
    "",
    "supersecretkey_change_in_production",
    "change_this_to_a_long_random_secret_key_in_production",
}


class Settings(BaseSettings):
    # Database
    DATABASE_URL: str = "postgresql://anima:anima_secret@localhost:5432/anima_hr"

    # Security
    SECRET_KEY: str = "supersecretkey_change_in_production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    # Anthropic
    ANTHROPIC_API_KEY: Optional[str] = None

    # Company
    COMPANY_NAME: str = "Mi Empresa SpA"
    COMPANY_RUT: str = "76.000.000-0"
    COMPANY_ADDRESS: str = "Santiago, Chile"
    COMPANY_PHONE: str = "+56 2 2000 0000"

    # Email (SMTP)
    SMTP_HOST: str = "smtp.zoho.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_NAME: str = "ANIMA HR"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
if settings.SECRET_KEY in PUBLIC_SECRET_KEYS:
    logging.getLogger(__name__).warning(
        "SECRET_KEY no configurada: se usa una temporal y las sesiones se cerrarán en cada reinicio."
    )
    settings.SECRET_KEY = secrets.token_urlsafe(48)

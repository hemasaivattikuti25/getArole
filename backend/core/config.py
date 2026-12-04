import os
from typing import List, Optional

try:
    from pydantic_settings import BaseSettings, SettingsConfigDict
except ImportError:
    try:
        from pydantic import BaseSettings  # type: ignore
        SettingsConfigDict = dict  # type: ignore
    except ImportError:
        from pydantic.v1 import BaseSettings  # type: ignore
        SettingsConfigDict = dict  # type: ignore


class AppSettings(BaseSettings):
    PROJECT_NAME: str = "getArole — Enterprise AI Screening & Job Discovery Platform"
    VERSION: str = "2.0.0"
    API_V1_STR: str = "/api/v1"
    APP_ENV: str = os.getenv("APP_ENV", "development")

    # Storage paths
    _CORE_DIR: str = os.path.abspath(os.path.dirname(__file__))
    _PARENT: str = os.path.dirname(_CORE_DIR)
    PROJECT_ROOT: str = os.path.dirname(_PARENT) if os.path.basename(_PARENT) == "backend" else _PARENT
    BASE_DIR: str = _PARENT
    DATA_DIR: str = os.path.join(PROJECT_ROOT, "data")
    FRONTEND_OUT_DIR: str = os.path.join(PROJECT_ROOT, "frontend", "out")
    PUBLIC_DIR: str = os.path.join(PROJECT_ROOT, "frontend", "public")
    STATIC_DIR: str = FRONTEND_OUT_DIR if os.path.exists(FRONTEND_OUT_DIR) else PUBLIC_DIR
    SAVED_JOBS_FILE: str = os.path.join(DATA_DIR, "jobs.json")
    DEFAULT_RESUME_PATH: Optional[str] = os.getenv("DEFAULT_RESUME_PATH", None)

    # Model configuration
    EMBEDDING_MODEL_NAME: str = "BAAI/bge-small-en-v1.5"

    # AI Providers
    NVIDIA_NIM_API_KEY: str = os.getenv("NVIDIA_NIM_API_KEY", "")
    NVIDIA_NIM_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_DEFAULT_MODEL: str = "meta/llama-3.1-70b-instruct"

    # CORS
    ALLOWED_ORIGINS: List[str] = [
        o.strip()
        for o in os.getenv("ALLOWED_ORIGINS", "https://getarole.in,https://getarole.com").split(",")
        if o.strip()
    ]

    @property
    def is_production(self) -> bool:
        return (os.getenv("APP_ENV", self.APP_ENV) or "").lower() == "production"

    model_config = SettingsConfigDict(case_sensitive=True)


Settings = AppSettings
settings = AppSettings()

os.makedirs(settings.DATA_DIR, exist_ok=True)

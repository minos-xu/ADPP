import secrets
import warnings
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AnyUrl,
    BeforeValidator,
    EmailStr,
    Field,
    HttpUrl,
    PostgresDsn,
    SecretStr,
    computed_field,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing_extensions import Self


def parse_cors(v: Any) -> list[str] | str:
    if isinstance(v, str) and not v.startswith("["):
        return [i.strip() for i in v.split(",") if i.strip()]
    elif isinstance(v, list | str):
        return v
    raise ValueError(v)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # Use top level .env file (one level above ./backend/)
        env_file="../.env",
        env_ignore_empty=True,
        extra="ignore",
    )
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = secrets.token_urlsafe(32)
    # 60 minutes * 24 hours * 8 days = 8 days
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 8
    FRONTEND_HOST: str = "http://localhost:5173"
    ENVIRONMENT: Literal["local", "staging", "production"] = "local"

    BACKEND_CORS_ORIGINS: Annotated[
        list[AnyUrl] | str, BeforeValidator(parse_cors)
    ] = []

    @computed_field  # type: ignore[prop-decorator]
    @property
    def all_cors_origins(self) -> list[str]:
        return [str(origin).rstrip("/") for origin in self.BACKEND_CORS_ORIGINS] + [
            self.FRONTEND_HOST
        ]

    PROJECT_NAME: str
    SENTRY_DSN: HttpUrl | None = None
    POSTGRES_SERVER: str
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str = ""
    POSTGRES_DB: str = ""

    @computed_field  # type: ignore[prop-decorator]
    @property
    def SQLALCHEMY_DATABASE_URI(self) -> PostgresDsn:
        return PostgresDsn.build(
            scheme="postgresql+psycopg",
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_SERVER,
            port=self.POSTGRES_PORT,
            path=self.POSTGRES_DB,
        )

    DOCUMENT_STORAGE_DIR: Path = Path("storage")
    MAX_UPLOAD_BYTES: int = Field(default=10 * 1024 * 1024, gt=0, le=50 * 1024 * 1024)
    REDIS_URL: str = "redis://127.0.0.1:56381/0"
    RELEASE_GUARDS_ENABLED: bool = False
    PUBLIC_SIGNUP_ENABLED: bool | None = None
    TRUSTED_PROXY_IP: str | None = None
    GUARD_NAMESPACE: str = Field(
        default="adpp:guards", pattern=r"^[a-zA-Z0-9:_-]{1,60}$"
    )
    LOGIN_PER_MINUTE: int = Field(default=12, ge=1, le=1000)
    LOGIN_ACCOUNT_PER_MINUTE: int = Field(default=6, ge=1, le=1000)
    UPLOAD_PER_MINUTE: int = Field(default=3, ge=1, le=1000)
    UPLOAD_PER_DAY: int = Field(default=12, ge=1, le=10000)
    UPLOAD_MAX_TOTAL_BYTES: int = Field(default=100 * 1024 * 1024, ge=1)
    UPLOAD_MIN_FREE_BYTES: int = Field(default=512 * 1024 * 1024, ge=0)
    ADPP_ADAPTIVE: bool = False
    ADPP_LEXICAL_WEIGHT: float = Field(default=1.0, gt=0, le=2)
    AGENT_PER_MINUTE: int = Field(default=3, ge=1, le=1000)
    AGENT_PER_DAY: int = Field(default=20, ge=1, le=10000)
    AGENT_GLOBAL_CONCURRENT: int = Field(default=1, ge=1, le=8)
    AGENT_MAX_MODEL_REQUESTS: int = Field(default=4, ge=1, le=5)
    MODEL_ACCOUNT_REQUESTS: int = Field(default=30, ge=1)
    MODEL_ACCOUNT_TOKENS: int = Field(default=60_000, ge=1)
    MODEL_GLOBAL_REQUESTS: int = Field(default=120, ge=1)
    MODEL_GLOBAL_TOKENS: int = Field(default=250_000, ge=1)
    MODEL_BUDGET_PERIOD: Literal["day", "run"] = "day"
    PROCESSING_MAX_RETRIES: int = Field(default=2, ge=0, le=5)
    OPENAI_API_KEY: SecretStr | None = None
    OPENAI_BASE_URL: HttpUrl = HttpUrl("https://api.openai.com/v1")
    OPENAI_MODEL: str | None = None
    LLM_TIMEOUT: float = Field(default=25, gt=0, le=50)
    LLM_MAX_INPUT_CHARS: int = Field(default=20_000, gt=0, le=200_000)
    LLM_MAX_OUTPUT_TOKENS: int = Field(default=1_500, gt=0, le=8_192)
    DEEPSEEK_DISABLE_THINKING: bool = True
    LLM_VALIDATION_RUN_ID: UUID | None = None
    LLM_VALIDATION_MAX_REQUESTS: int = Field(default=6, ge=1, le=6)

    RAG_EMBEDDING_BACKEND: Literal["disabled", "local", "api"] = "disabled"
    RAG_EMBEDDING_MODEL: str = Field(
        default="BAAI/bge-small-zh-v1.5", min_length=1, max_length=200
    )
    RAG_EMBEDDING_MODEL_PATH: Path | None = None
    RAG_EMBEDDING_BASE_URL: HttpUrl | None = None
    RAG_EMBEDDING_API_KEY: SecretStr | None = None
    RAG_EMBEDDING_DIMENSION: int = Field(default=512, ge=1, le=4096)
    RAG_EMBEDDING_TIMEOUT: float = Field(default=15, gt=0, le=45)
    RAG_CHUNK_SIZE: int = Field(default=400, ge=20, le=2000)
    RAG_CHUNK_OVERLAP: int = Field(default=80, ge=0, le=1000)
    RAG_MAX_INDEX_CHARS: int = Field(default=100_000, ge=1, le=200_000)
    RAG_MAX_INDEX_CHUNKS: int = Field(default=400, ge=1, le=1000)
    RAG_TOP_K: int = Field(default=5, ge=1, le=12)
    RAG_MIN_SCORE: float = Field(default=0.50, ge=0, le=1)
    RAG_MAX_CONTEXT_CHARS: int = Field(default=6000, ge=20, le=24000)

    @model_validator(mode="after")
    def _check_rag_chunk_overlap(self) -> Self:
        if self.RAG_CHUNK_OVERLAP >= self.RAG_CHUNK_SIZE // 2:
            raise ValueError(
                "RAG_CHUNK_OVERLAP must be less than half of RAG_CHUNK_SIZE"
            )
        return self

    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_PORT: int = 587
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None
    EMAILS_FROM_EMAIL: EmailStr | None = None
    EMAILS_FROM_NAME: str | None = None

    @model_validator(mode="after")
    def _set_default_emails_from(self) -> Self:
        if not self.EMAILS_FROM_NAME:
            self.EMAILS_FROM_NAME = self.PROJECT_NAME
        return self

    EMAIL_RESET_TOKEN_EXPIRE_HOURS: int = 48

    @computed_field  # type: ignore[prop-decorator]
    @property
    def emails_enabled(self) -> bool:
        return bool(self.SMTP_HOST and self.EMAILS_FROM_EMAIL)

    EMAIL_TEST_USER: EmailStr = "test@example.com"
    FIRST_SUPERUSER: EmailStr
    FIRST_SUPERUSER_PASSWORD: str

    def _check_default_secret(self, var_name: str, value: str | None) -> None:
        if value == "changethis":
            message = (
                f'The value of {var_name} is "changethis", '
                "for security, please change it, at least for deployments."
            )
            if self.ENVIRONMENT == "local":
                warnings.warn(message, stacklevel=1)
            else:
                raise ValueError(message)

    @model_validator(mode="after")
    def _enforce_non_default_secrets(self) -> Self:
        self._check_default_secret("SECRET_KEY", self.SECRET_KEY)
        self._check_default_secret("POSTGRES_PASSWORD", self.POSTGRES_PASSWORD)
        self._check_default_secret(
            "FIRST_SUPERUSER_PASSWORD", self.FIRST_SUPERUSER_PASSWORD
        )

        if self.ENVIRONMENT == "production" and (
            not self.RELEASE_GUARDS_ENABLED
            or len(self.SECRET_KEY) < 32
            or len(self.FIRST_SUPERUSER_PASSWORD) < 16
            or len(self.POSTGRES_PASSWORD) < 16
        ):
            raise ValueError(
                "Production requires release guards and strong credentials."
            )
        return self


settings = Settings()  # type: ignore

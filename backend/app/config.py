"""Application settings, read from environment variables and an optional .env file.

Owner: P2. Every key has a safe default for local development, so a missing .env never
breaks startup. The only hard requirement is JWT_SECRET when APP_ENV=prod.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]

_DEV_JWT_SECRET = "dev-only-insecure-secret-change-me"

StubArea = Literal["vision", "trust", "rules", "report", "agents"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    APP_ENV: Literal["dev", "test", "demo", "prod"] = "dev"

    JWT_SECRET: str = ""
    JWT_EXPIRE_MINUTES: int = 720

    DATA_DIR: Path = Path("./data")
    DATABASE_URL: str = ""

    USE_STUBS_VISION: bool = True
    USE_STUBS_TRUST: bool = True
    USE_STUBS_RULES: bool = True
    USE_STUBS_REPORT: bool = True
    USE_STUBS_AGENTS: bool = True

    DEMO_MODE: bool = False

    # P1 detector backbone: resnet18 (CPU friendly), wide_resnet50_2 (heavier), tiny-random (tests)
    VISION_BACKBONE: str = "resnet18"
    # Operator screen "Upload photo" (C-068): a photo FILE goes through the same gate, crop, model
    # and thresholds as a camera frame; its record's camera_id starts with "source=file". Off by
    # default: production scans come from the live camera only (C-006).
    ALLOW_FILE_SCANS: bool = False

    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    LYZR_API_KEY: str = ""
    LYZR_BASE_URL: str = ""
    LYZR_AGENT_ID_REVIEW: str = ""
    LYZR_AGENT_ID_RULE_DRAFTING: str = ""
    LYZR_AGENT_ID_ADVISOR: str = ""
    # Lyzr budget (R-28). Retries count as calls. The free plan has 20 credits a month, about
    # 0.04 per call (one measurement), so 40 calls a day is a ceiling, not a target.
    LYZR_TIMEOUT_SECONDS: int = Field(default=20, ge=1, le=120)
    LYZR_MAX_CALLS_PER_RUN: int = Field(default=4, ge=0, le=20)
    LYZR_MAX_CALLS_PER_DAY: int = Field(default=40, ge=0, le=1000)

    # Mid-shift alerts (R-30): the rolling window is the last N scans; rules wait for a full
    # window and fire again only N scans later (counted in scans: a replay has no wall clock).
    ALERT_WINDOW_SCANS: int = Field(default=30, ge=5, le=500)

    # Six-decimal strings, never floats (contract rule 3.1).
    RESCAN_P0: str = Field(default="0.030000", pattern=r"^\d+\.\d{6}$")
    RESCAN_ALPHA: str = Field(default="0.050000", pattern=r"^\d+\.\d{6}$")

    SMTP_URL: str = ""  # smtp://user:pass@host:587 (STARTTLS) or smtps://user:pass@host:465
    SMTP_FROM: str = "inspect-chain@localhost"

    # Factory accounts: one-time codes (C-059)
    OTP_TTL_SECONDS: int = Field(default=600, ge=60, le=3600)  # a code is valid 10 minutes
    OTP_RESEND_SECONDS: int = Field(default=30, ge=10, le=600)  # wait before "send again"
    OTP_MAX_ATTEMPTS: int = Field(default=5, ge=1, le=10)  # wrong codes before a new one is needed
    OTP_MAX_SENDS: int = Field(default=5, ge=1, le=10)  # sends per code request
    REGISTRATION_TTL_MINUTES: int = Field(default=30, ge=5, le=1440)
    REMEMBER_ME_DAYS: int = Field(default=30, ge=1, le=90)
    # SMS provider: "" (none), "twilio", or "webhook" (POST {to, message} to SMS_WEBHOOK_URL)
    SMS_PROVIDER: Literal["", "twilio", "webhook"] = ""
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_FROM: str = ""
    SMS_WEBHOOK_URL: str = ""
    SMS_WEBHOOK_TOKEN: str = ""
    # Without SMTP / SMS set up, codes are written to the server log instead of being sent.
    # Never in APP_ENV=prod: there a missing provider is an error and no code is ever logged.
    OTP_DEV_FALLBACK: bool = True
    PUBLIC_BASE_URL: str = "http://localhost:5173"  # where buyer links point
    # Offline verifier page the report's QR code points at (R-24, C-044 link format). Empty =
    # PUBLIC_BASE_URL + "/verifier/index.html". Set it when the page is hosted elsewhere.
    VERIFIER_URL: str = ""
    # Audit report PDF: printed by headless Edge or Chrome (services/report/pdf.py). Off, or no
    # browser found: the HTML report is kept and served instead (same content).
    REPORT_PDF: bool = True
    PDF_BROWSER: str = ""  # full path to a Chromium-based browser; empty = find Edge / Chrome
    SARVAM_API_KEY: str = ""

    @field_validator("DATA_DIR")
    @classmethod
    def _resolve_data_dir(cls, v: Path) -> Path:
        return v if v.is_absolute() else (REPO_ROOT / v).resolve()

    @model_validator(mode="after")
    def _finalise(self) -> "Settings":
        if not self.DATABASE_URL:
            self.DATABASE_URL = f"sqlite:///{(self.DATA_DIR / 'inspect_chain.db').as_posix()}"
        if not self.JWT_SECRET:
            if self.APP_ENV == "prod":
                raise ValueError(
                    "JWT_SECRET must be set when APP_ENV=prod. Copy .env.example to .env and set it."
                )
            self.JWT_SECRET = _DEV_JWT_SECRET
        return self

    @property
    def using_dev_jwt_secret(self) -> bool:
        return self.JWT_SECRET == _DEV_JWT_SECRET

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def use_stub(self, area: StubArea) -> bool:
        return bool(getattr(self, f"USE_STUBS_{area.upper()}"))

    def stub_flags(self) -> dict[str, bool]:
        return {a: self.use_stub(a) for a in ("vision", "trust", "rules", "report", "agents")}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()

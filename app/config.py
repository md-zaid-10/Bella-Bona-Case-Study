import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def cfg() -> dict:
    """Read on every call, so edits to config.yaml apply to the next search."""
    return yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))


DATABASE_URL = os.getenv("DATABASE_URL") or "postgresql://lead:lead@localhost:5433/leads"
REDIS_URL = os.getenv("REDIS_URL") or "redis://localhost:6380/0"
CONTACT = os.getenv("CONTACT_EMAIL") or "no-contact-set"
USER_AGENT = f"NurembergLeadEngine/1.0 (student case study; {CONTACT})"

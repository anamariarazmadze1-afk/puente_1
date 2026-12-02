"""Read secrets from Streamlit secrets when deployed, or from .env locally (AGENTS.md, Streamlit Cloud notes).

st.secrets is checked first; a missing .env file is fine (load_dotenv then does nothing).
"""

import os

from dotenv import load_dotenv

from puente.config import ROOT

load_dotenv(ROOT / ".env")


def get_secret(name: str) -> str | None:
    """Return a secret from st.secrets (deployed) or the environment / .env (local). Never logs it."""
    try:
        import streamlit as st

        if name in st.secrets:
            value = str(st.secrets[name])
            os.environ[name] = value  # Streamlit secrets win over .env / environment values
            return value
    except Exception:  # no secrets.toml locally, or not running under Streamlit
        pass
    return os.getenv(name) or None


def drill_mode() -> bool:
    """DRILL_MODE (secrets or .env). On unless set to 0, false, off or no: then the 112 links really dial."""
    value = get_secret("DRILL_MODE")
    return (value or "").strip().lower() not in {"0", "false", "off", "no"}


def load_api_key() -> bool:
    """Make ANTHROPIC_API_KEY available to the SDK. Returns False if it is missing."""
    return get_secret("ANTHROPIC_API_KEY") is not None

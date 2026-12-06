"""Settings come from environment variables (.env). Only provider names change between
development (mock / Ollama) and production (Gemini)."""
import os
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # python-dotenv is optional
    pass

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "studio.db"
PROMPT_DIR = Path(__file__).resolve().parent / "prompts"


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()

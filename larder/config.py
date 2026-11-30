"""Settings, all from the environment. Nothing server-specific lives in the code.

Larder reads `~/.config/larder/larder.env` first (override the path with LARDER_ENV), then any extra env files listed in
LARDER_ENV_FILES (colon-separated), then the Paprika credentials file. Files are parsed here, never shell-sourced, and a
variable already set in the process always wins.

  TODOIST_API_TOKEN        Todoist API token
  LARDER_TODOIST_PROJECT   id of the Todoist project that is your grocery list (required for Todoist sync)
  LARDER_CHECK_PROJECT     where the "check pantry for items" task goes (default: your Inbox)
  OPENROUTER_API_KEY       LLM key for ingredient parsing, store sections, swaps, bake/cook
                           (or LARDER_KEY_FILE: a file containing an OPENROUTER_API_KEY=... line)
  LARDER_PAPRIKA_ENV       file holding PAPRIKA_EMAIL / PAPRIKA_PASSWORD (default ~/.config/larder/paprika.env;
                           the in-app Connect form writes it, mode 600)
  LARDER_DATA              data directory (default ./data)        LARDER_PORT   HTTP port (default 8899)
  LARDER_DEMO=1            demo/test mode: never syncs or calls any external service (see scripts/demo_seed.py)
"""
import os
from pathlib import Path


def _expand(p: str | Path) -> Path:
    return Path(os.path.expanduser(str(p)))


def _parse(f: Path) -> None:
    try:
        text = f.read_text()
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().removeprefix("export ").strip()
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        os.environ.setdefault(k, v)


LOCAL_ENV = _expand(os.environ.get("LARDER_ENV", "~/.config/larder/larder.env"))
_parse(LOCAL_ENV)
for _extra in filter(None, os.environ.get("LARDER_ENV_FILES", "").split(":")):
    _parse(_expand(_extra))
PAPRIKA_ENV = _expand(os.environ.get("LARDER_PAPRIKA_ENV", "~/.config/larder/paprika.env"))
_parse(PAPRIKA_ENV)


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


ROOT = Path(__file__).resolve().parent.parent
DATA = _expand(env("LARDER_DATA", str(ROOT / "data")))
PHOTOS = DATA / "photos"
DB_PATH = DATA / "larder.sqlite3"
PORT = int(env("LARDER_PORT", "8899"))

TODOIST_PROJECT_ID = env("LARDER_TODOIST_PROJECT")
# LLM calls go straight to OpenRouter.
LLM_URL = env("LARDER_LLM_URL", "https://openrouter.ai/api/v1/chat/completions")
LLM_MODEL = env("LARDER_LLM_MODEL", "google/gemini-2.5-flash-lite")
KEY_FALLBACK_FILE = _expand(env("LARDER_KEY_FILE")) if env("LARDER_KEY_FILE") else None


def llm_key() -> str:
    """OPENROUTER_API_KEY from the environment, else from the file named by LARDER_KEY_FILE."""
    k = env("OPENROUTER_API_KEY")
    if k or not KEY_FALLBACK_FILE:
        return k
    try:
        for line in KEY_FALLBACK_FILE.read_text().splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


DEMO = env("LARDER_DEMO") == "1"          # demo/test mode: no syncing, no network, no accounts

TODOIST_POLL_S = int(env("LARDER_TODOIST_POLL_S", "120"))
PAPRIKA_POLL_S = int(env("LARDER_PAPRIKA_POLL_S", "1800"))

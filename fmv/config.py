import os
from pathlib import Path

import yaml


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def load_config(path: str | None = None) -> dict:
    root = Path(path or os.environ.get("FMV_CONFIG", "config.yaml")).resolve()
    _load_dotenv(root.parent / ".env")
    _load_dotenv(Path.cwd() / ".env")      # a market folder (markets/<name>/) can share the repo-root .env
    cfg = yaml.safe_load(root.read_text())
    cfg["_root"] = str(root.parent)
    # Model settings can be changed from .env without editing config.yaml, e.g. to use a free local model:
    #   FMV_LLM_PROVIDER=ollama   FMV_LLM_MODEL=llama3.1   FMV_LLM_BASE_URL=http://localhost:11434/v1
    llm = cfg.setdefault("llm", {})
    for key, var in (("provider", "FMV_LLM_PROVIDER"), ("model", "FMV_LLM_MODEL"), ("base_url", "FMV_LLM_BASE_URL"),
                     ("timeout", "FMV_LLM_TIMEOUT")):
        if os.environ.get(var):
            llm[key] = int(os.environ[var]) if key == "timeout" else os.environ[var]
    data_dir = Path(cfg["storage"]["dir"])
    if not data_dir.is_absolute():
        data_dir = root.parent / data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg["storage"]["dir"] = str(data_dir)
    return cfg

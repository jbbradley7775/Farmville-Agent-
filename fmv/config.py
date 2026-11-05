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
    cfg = yaml.safe_load(root.read_text())
    cfg["_root"] = str(root.parent)
    data_dir = Path(cfg["storage"]["dir"])
    if not data_dir.is_absolute():
        data_dir = root.parent / data_dir
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg["storage"]["dir"] = str(data_dir)
    return cfg

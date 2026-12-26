import hashlib, os, tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load_env(path=ROOT / ".env"):
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.strip().strip("'\"")
                if v:
                    os.environ.setdefault(k.strip(), v)


def load(path=ROOT / "config.toml"):
    raw = Path(path).read_bytes()
    cfg = tomllib.loads(raw.decode())
    cfg["sha256"] = hashlib.sha256(raw).hexdigest()
    cfg["prompt_text"] = {p: (ROOT / "prompts" / f"{p}.md").read_text().strip() for p in cfg["prompts"]}
    keys = [m["key"] for m in cfg["models"]]
    if len(set(keys)) != len(keys):
        raise ValueError("model keys must be unique")
    return cfg

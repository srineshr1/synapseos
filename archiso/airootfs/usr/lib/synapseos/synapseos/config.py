"""Load and save ~/.config/synapseos/config.toml."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .paths import config_file

try:
    import tomllib
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]


MODES = ("observe", "assist", "act")
DEFAULT_MODEL = "grok-4.6"
DEFAULT_BASE_URL = "https://api.x.ai/v1"


PROVIDERS = {
    "xai": (DEFAULT_BASE_URL, DEFAULT_MODEL, "XAI_API_KEY"),
    "openai": ("https://api.openai.com/v1", "gpt-4.1-mini", "OPENAI_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4.1-mini", "OPENROUTER_API_KEY"),
    "ollama": ("http://localhost:11434/v1", "llama3.1", ""),
    "custom": ("", "", ""),
}


@dataclass
class ModelConfig:
    provider: str = "xai"
    base_url: str = ""
    model: str = ""
    api_key: str = ""

    def __post_init__(self):
        base, model, _ = PROVIDERS.get(self.provider, ("", "", ""))
        self.base_url = (self.base_url or base).rstrip("/")
        self.model = self.model or model

    def validate(self):
        url = urlsplit(self.base_url)
        if (self.provider not in PROVIDERS or not self.model or not url.hostname
                or url.scheme not in {"http", "https"} or url.query or url.fragment or url.username):
            raise ValueError("Choose a valid provider, model and HTTP(S) API base URL")


@dataclass
class PolicyConfig:
    mode: str = "observe"
    paused: bool = False


@dataclass
class OverlayConfig:
    hotkey: str = "Meta+S"


@dataclass
class Config:
    model: ModelConfig = field(default_factory=ModelConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    overlay: OverlayConfig = field(default_factory=OverlayConfig)

    def api_key(self) -> str:
        env = PROVIDERS.get(self.model.provider, ("", "", ""))[2]
        return (
            (os.environ.get(env) if env else "")
            or os.environ.get("SYNAPSEOS_API_KEY")
            or self.model.api_key
            or ""
        ).strip()

    def ready(self) -> bool:
        return self.has_key() or self.model.provider in {"ollama", "custom"}

    def has_key(self) -> bool:
        return bool(self.api_key())


def load(path: Path | None = None) -> Config:
    target = path or config_file()
    cfg = Config()
    if not target.is_file() or tomllib is None:
        return _clamp(cfg)
    try:
        data = tomllib.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _clamp(cfg)
    if not isinstance(data, dict):
        return _clamp(cfg)
    model = data.get("model")
    if isinstance(model, dict):
        cfg.model = ModelConfig(**{k: v for k, v in model.items()
                                   if k in vars(cfg.model) and isinstance(v, str)})
    _apply(cfg.policy, data.get("policy"))
    _apply(cfg.overlay, data.get("overlay"))
    return _clamp(cfg)


def save(cfg: Config, path: Path | None = None) -> None:
    target = path or config_file()
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    text = _dump(cfg)
    fd, tmp = tempfile.mkstemp(prefix="cfg.", dir=str(target.parent), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(tmp, 0o600)
        os.replace(tmp, target)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def set_api_key(key: str, path: Path | None = None) -> Config:
    cfg = load(path)
    cfg.model.api_key = key.strip()
    save(cfg, path)
    return cfg


def _clamp(cfg: Config) -> Config:
    if cfg.policy.mode not in MODES:
        cfg.policy.mode = "observe"
    return cfg


def _apply(obj: Any, data: Any) -> None:
    if not isinstance(data, dict):
        return
    for key, value in data.items():
        if hasattr(obj, key):
            setattr(obj, key, value)


def _dump(cfg: Config) -> str:
    raw = asdict(cfg)
    lines = [
        "# SynapseOS assistant. Mode 0600. Prefer provider keys in the environment.",
        "",
    ]
    for section, values in raw.items():
        lines.append(f"[{section}]")
        for key, value in values.items():
            lines.append(f"{key} = {_toml_value(value)}")
        lines.append("")
    return "\n".join(lines)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    text = "" if value is None else str(value)
    return json.dumps(text, ensure_ascii=False)

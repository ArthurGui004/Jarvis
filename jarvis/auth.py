"""Local configuration and password storage for Jarvis."""

import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path

from pwdlib import PasswordHash
from dotenv import load_dotenv

PASSWORD_HASH = PasswordHash.recommended()
DEFAULT_CONFIG = {
    "projects_dir": "",
    "obsidian_dir": "",
    "calendar_keywords": [],
}
REQUIRED_CONFIG_FIELDS = {
    "projects_dir": "Pasta de projetos",
    "obsidian_dir": "Pasta do Obsidian",
}


@dataclass(frozen=True)
class Settings:
    """Paths and process secret loaded from local-only configuration."""

    data_dir: Path
    config_path: Path
    session_secret: str


def load_settings(*, data_dir: Path | None = None) -> Settings:
    """Create missing or malformed configuration with safe defaults."""
    resolved_dir = (data_dir or Path.home() / ".jarvis").expanduser().resolve()
    resolved_dir.mkdir(parents=True, exist_ok=True)
    config_path = resolved_dir / "config.json"
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or not all(isinstance(key, str) for key in config):
            raise ValueError("invalid config")
        if any(
            key in DEFAULT_CONFIG and key != "calendar_keywords" and not isinstance(value, str)
            for key, value in config.items()
        ) or (
            "calendar_keywords" in config
            and (
                not isinstance(config["calendar_keywords"], list)
                or any(not isinstance(word, str) for word in config["calendar_keywords"])
            )
        ):
            raise ValueError("invalid config values")
        merged = {**DEFAULT_CONFIG, **{key: value for key, value in config.items() if key in DEFAULT_CONFIG}}
    except (OSError, ValueError, json.JSONDecodeError):
        merged = DEFAULT_CONFIG.copy()
    config_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
    # An in-memory key makes browser sessions expire when this process ends.
    secret = secrets.token_urlsafe(48)
    return Settings(data_dir=resolved_dir, config_path=config_path, session_secret=secret)


class AuthStore:
    """Persist and verify a password using a modern Argon2 hash."""

    def __init__(self, config_path: Path):
        self.config_path = config_path
        self.auth_path = config_path.with_name("auth.json")

    def _read(self) -> dict[str, object]:
        try:
            data = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            data = DEFAULT_CONFIG.copy()
        if not isinstance(data, dict):
            return DEFAULT_CONFIG.copy()
        return {**DEFAULT_CONFIG, **{key: value for key, value in data.items() if key in DEFAULT_CONFIG}}

    def has_password(self) -> bool:
        return bool(self._read_auth().get("password_hash"))

    def config(self) -> dict[str, object]:
        return self._read()

    def config_errors(self, values: dict[str, str]) -> dict[str, str]:
        errors = {}
        for field, label in REQUIRED_CONFIG_FIELDS.items():
            raw_value = values.get(field, "").strip()
            if not raw_value:
                errors[field] = f"Informe {label.lower()}."
                continue
            path = Path(raw_value).expanduser()
            if not path.is_absolute() or not path.is_dir():
                errors[field] = "Informe o caminho absoluto de uma pasta existente."
            elif field == "projects_dir" and not os.access(path, os.R_OK | os.X_OK):
                errors[field] = "A pasta de projetos precisa permitir leitura e pesquisa."
            elif field == "obsidian_dir" and not os.access(path, os.W_OK | os.X_OK):
                errors[field] = "A pasta do Obsidian precisa permitir gravação."
        return errors

    def config_complete(self) -> bool:
        config = self._read()
        values = {field: str(config.get(field, "")) for field in REQUIRED_CONFIG_FIELDS}
        return not self.config_errors(values)

    def save_config(self, values: dict[str, str]) -> None:
        config = self._read()
        for field in REQUIRED_CONFIG_FIELDS:
            config[field] = str(Path(values[field]).expanduser().resolve())
        self.config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def save_calendar_keywords(self, keywords: list[str]) -> None:
        config = self._read()
        config["calendar_keywords"] = list(dict.fromkeys(word.strip() for word in keywords if word.strip()))
        self.config_path.write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def set_password(self, password: str) -> None:
        auth = {"password_hash": PASSWORD_HASH.hash(password)}
        self.auth_path.write_text(json.dumps(auth, indent=2) + "\n", encoding="utf-8")
        try:
            self.auth_path.chmod(0o600)
        except OSError:
            pass

    def _read_auth(self) -> dict[str, object]:
        try:
            data = json.loads(self.auth_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            data = {}
        return data if isinstance(data, dict) else {}

    def verify_password(self, password: str) -> bool:
        stored = self._read_auth().get("password_hash")
        if not isinstance(stored, str):
            return False
        try:
            return PASSWORD_HASH.verify(password, stored)
        except (ValueError, TypeError):
            return False

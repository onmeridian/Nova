"""scripts/make_env.py and the example settings give a backend that can start."""

import importlib.util
import shutil
from pathlib import Path

from cryptography.fernet import Fernet
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_env", ROOT / "scripts" / "make_env.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_writes_usable_secrets_and_never_overwrites(tmp_path):
    shutil.copy(ROOT / ".env.example", tmp_path / ".env.example")
    assert module.make_env(tmp_path) is True
    values = dotenv_values(tmp_path / ".env")
    assert len(values["JWT_SECRET"]) >= 32 and len(values["JWT_REFRESH_SECRET"]) >= 32
    assert values["JWT_SECRET"] != values["JWT_REFRESH_SECRET"]
    Fernet(values["CREDENTIAL_ENCRYPTION_KEY"].encode())
    before = (tmp_path / ".env").read_bytes()
    assert module.make_env(tmp_path) is False
    assert (tmp_path / ".env").read_bytes() == before

"""C1 KEY 落盘加密守护:secret_box 往返 + provider_store 磁盘密文/内存明文 + migrate 幂等 + public 脱敏。

数据目录用 monkeypatch.setenv 隔离(自动还原 → 不污染真实 data/ 与其它测试)。
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from cliagent.sessions import data_paths, provider_store as ps, secret_box  # noqa: E402


@pytest.fixture
def data_root(monkeypatch, tmp_path):
    monkeypatch.setenv("CLIAGENT_DATA_DIR", str(tmp_path))   # secret_box .secretkey + providers 都落这
    return tmp_path


def test_secret_box_roundtrip_and_legacy(data_root):
    t = secret_box.encrypt("sk-LIVE-9999")
    assert secret_box.is_encrypted(t) and t.startswith("enc:v1:")
    assert secret_box.decrypt(t) == "sk-LIVE-9999"
    assert secret_box.decrypt("sk-old-plain") == "sk-old-plain"   # 旧明文 passthrough(迁移读取兼容)
    assert secret_box.encrypt("") == "" and secret_box.decrypt("") == ""


def test_decrypt_wrong_key_raises_keymismatch(data_root):
    # 密文存在但密钥被换 → 抛语义化 SecretKeyMismatch(不静默返回脏值/不 500)
    from cryptography.fernet import Fernet
    t = secret_box.encrypt("sk-LIVE-9999")                       # 用 K1 加密
    secret_box._key_path().write_bytes(Fernet.generate_key())    # 换成 K2
    with pytest.raises(secret_box.SecretKeyMismatch):
        secret_box.decrypt(t)                                    # K2 解 K1 密文 → InvalidToken → SecretKeyMismatch


def test_disk_ciphertext_memory_plaintext(data_root):
    p = ps.create({"name": "渠道", "api_key": "sk-DISK-ABCD"})
    pid = p["id"]
    assert p["api_key"] == "sk-DISK-ABCD"                          # 返回内存明文
    raw = json.loads((data_paths.providers_dir() / f"{pid}.json").read_text("utf-8"))
    assert raw["api_key"].startswith("enc:v1:")                   # 磁盘密文
    assert ps.get(pid)["api_key"] == "sk-DISK-ABCD"               # 读回解密=明文
    assert ps.public(ps.get(pid))["api_key"] == "••••ABCD"        # 脱敏=明文尾4位


def test_migrate_encrypts_legacy_plaintext_idempotent(data_root):
    d = data_paths.providers_dir()
    d.mkdir(parents=True, exist_ok=True)
    pid = "pv_legacy123"
    (d / f"{pid}.json").write_text(json.dumps(
        {"id": pid, "name": "旧", "api_key": "sk-PLAINTEXT-7777", "created": 1, "updated": 1}), "utf-8")
    assert ps.migrate() >= 1
    raw = json.loads((d / f"{pid}.json").read_text("utf-8"))
    assert raw["api_key"].startswith("enc:v1:")                   # 迁移后磁盘密文
    assert ps.get(pid)["api_key"] == "sk-PLAINTEXT-7777"          # 解密回原值
    assert ps.migrate() == 0                                      # 幂等

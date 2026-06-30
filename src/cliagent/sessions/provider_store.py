"""提供商库持久化(中间层,CRUD 原子)—— 软件级,落 `data/providers/<id>.json`,单一真相源。

一提供商一文件。原始文件含 KEY(api_key/auth_token);**脱敏只读投影** public() 给 UI/HTTP,
KEY 永不离开后端(前端只拿 provider_id 引用 + 脱敏视图)。data/ 不入仓(data/.gitignore)。

提供商 schema:
  { id, name, mode("claude"|"reclaude"), base_url, api_key, auth_token,
    model(全名), models[全名列表→C-4], cli_path, created, updated }
写经临时文件 + os.replace 原子替换(独立文件,读永远看到完整 JSON)。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from . import data_paths, secret_box

_SECRET_KEYS = ("api_key", "auth_token")


class ProviderNotFound(Exception):
    """提供商不存在 → 端点 404。"""

    def __init__(self, pid: str):
        self.pid = pid
        super().__init__(f"提供商不存在:{pid}")


def _root(root: Path | None) -> Path:
    return root or data_paths.providers_dir()


def _file(pid: str, root: Path | None) -> Path:
    return _root(root) / f"{Path(pid).name}.json"   # 防目录穿越:只取文件名部分


def _mask(v: str | None) -> str:
    """KEY 脱敏:仅留尾 4 位标识(空→空)。原文永不出后端。"""
    return ("••••" + v[-4:]) if v else ""


def public(provider: dict) -> dict:
    """脱敏只读投影:KEY 字段替换为尾 4 位标识。给 UI / HTTP GET 用(SoT 仍是磁盘原文)。"""
    return {**provider, **{k: _mask(provider.get(k)) for k in _SECRET_KEYS}}


def _decrypted(raw: dict) -> dict:
    """磁盘原文 → 内存明文:KEY 字段解密(旧明文 passthrough)。读路径统一经此 → 内存永远明文。"""
    out = dict(raw)
    for k in _SECRET_KEYS:
        if raw.get(k):
            out[k] = secret_box.decrypt(raw[k])
    return out


# ----------------------------- 只读 -----------------------------
def list_providers(root: Path | None = None) -> list[dict]:
    d = _root(root)
    if not d.exists():
        return []
    out = [_decrypted(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(d.glob("*.json"))]
    out.sort(key=lambda x: x.get("created", 0))
    return out


def get(pid: str, root: Path | None = None) -> dict | None:
    p = _file(pid, root)
    return _decrypted(json.loads(p.read_text(encoding="utf-8"))) if p.exists() else None


# ----------------------------- 写(原子) -----------------------------
def _write(provider: dict, root: Path | None) -> dict:
    """落盘(原子)。KEY 字段加密后写盘(写前自检:解密==原值才替换 → 不丢 KEY),
    返回的 dict 仍是明文(调用方即用)。磁盘永远是「旧文件」或「已验证的新密文文件」。"""
    p = _file(provider["id"], root)
    p.parent.mkdir(parents=True, exist_ok=True)
    on_disk = dict(provider)
    for k in _SECRET_KEYS:
        if provider.get(k):
            enc = secret_box.encrypt(provider[k])
            if secret_box.decrypt(enc) != provider[k]:
                raise RuntimeError(f"KEY 加密自检失败({k}):拒绝落盘以防丢 KEY")
            on_disk[k] = enc
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(on_disk, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)   # 原子替换
    return provider


def create(definition: dict, root: Path | None = None) -> dict:
    now = time.time()
    provider = {**definition, "id": "pv_" + uuid.uuid4().hex, "created": now, "updated": now}
    return _write(provider, root)


def update(pid: str, patch: dict, root: Path | None = None) -> dict:
    cur = get(pid, root)
    if cur is None:
        raise ProviderNotFound(pid)
    # id/created 不可被 patch 覆盖(单一信源:身份与创建时间只由 create 定)
    merged = {**cur, **patch, "id": cur["id"], "created": cur["created"], "updated": time.time()}
    return _write(merged, root)


def delete(pid: str, root: Path | None = None) -> None:
    p = _file(pid, root)
    if not p.exists():
        raise ProviderNotFound(pid)
    p.unlink()


def migrate(root: Path | None = None) -> int:
    """一次性迁移:磁盘上仍是明文的 KEY 加密回写(读→encrypt→写前自检→原子替换)。返回迁移条数。
    幂等(无明文 → 0);原子写 + _write 自检保证不丢不坏 → 无需另留明文备份(明文备份与本功能相悖)。"""
    d = _root(root)
    if not d.exists():
        return 0
    n = 0
    for p in sorted(d.glob("*.json")):
        raw = json.loads(p.read_text(encoding="utf-8"))
        if any(raw.get(k) and not secret_box.is_encrypted(raw[k]) for k in _SECRET_KEYS):
            _write(_decrypted(raw), root)   # _decrypted→明文(旧文 passthrough);_write→加密+自检+原子写
            n += 1
    return n

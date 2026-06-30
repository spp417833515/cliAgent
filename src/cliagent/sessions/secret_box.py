"""KEY 落盘加解密(逻辑层 · 纯能力 · 单一信源)。

第一性:provider 的 api_key/auth_token 落盘不该明文。本模块只管"明文 ↔ 密文"转换,
不感知调用方、不读全局状态(除自己的密钥文件)。Store 落盘前 encrypt、读出后 decrypt,
内存中永远是明文(供 _build_env 注入),磁盘上永远是密文。

实现:Fernet 对称认证加密(cryptography,已在依赖锁内)。密钥机器本地,落
`data/.secretkey`(0600,data/ 不入 git)。密文带 `enc:v1:` 前缀以辨识与升级版本。
decrypt 容忍旧明文(无前缀 → 原样返回)——仅供"读到旧明文→加密回写"的一次性迁移,
不是永久双链路(迁移后磁盘单信源全密文)。
"""
from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from . import data_paths

_PREFIX = "enc:v1:"


def _key_path() -> Path:
    return data_paths.data_dir() / ".secretkey"


def _fernet() -> Fernet:
    p = _key_path()
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(Fernet.generate_key())
        try:
            os.chmod(p, 0o600)   # 仅本人可读(POSIX;Windows 上 ACL 由目录继承,best-effort)
        except OSError:
            pass
    return Fernet(p.read_bytes())


def is_encrypted(value: str | None) -> bool:
    return bool(value) and value.startswith(_PREFIX)


def encrypt(plain: str | None) -> str:
    """明文 → `enc:v1:<密文>`。空值原样返回(空 KEY 无需加密)。"""
    if not plain:
        return plain or ""
    return _PREFIX + _fernet().encrypt(plain.encode("utf-8")).decode("ascii")


class SecretKeyMismatch(Exception):
    """密文存在但无法用当前 data/.secretkey 解密(密钥被换/丢失,或密文损坏)。

    配置层损坏、不可自愈、非服务器故障 → 上层转译为 HTTP 409(同 WorkbenchCorrupt 类别)。
    """


def decrypt(token: str | None) -> str:
    """`enc:v1:<密文>` → 明文。无前缀(旧明文)或空 → 原样返回(迁移读取兼容)。

    密文解不开(密钥被换/丢失或密文损坏)→ 抛语义化 SecretKeyMismatch(不静默、不降级、不返回脏值)。
    """
    if not token or not token.startswith(_PREFIX):
        return token or ""
    try:
        return _fernet().decrypt(token[len(_PREFIX):].encode("ascii")).decode("utf-8")
    except InvalidToken as e:
        raise SecretKeyMismatch("provider KEY 解密失败:data/.secretkey 可能被更换/损坏,或密文损坏") from e

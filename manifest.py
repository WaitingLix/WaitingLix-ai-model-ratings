#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""manifest.py — AA 加密清单的引用解析与解密

只取 ``outputSpeed``。本模块只负责「引用解析 + 解密 + 取数」，不发请求（网络在 scraper.py）。

数据入口（每次运行都要从页面重新读：path 带哈希、key 随之变化，不能写死）：

    1. 页面内嵌数据里的 ``"manifest":{"path":…,"key":…}``
    2. GET path 拿到密文
    3. AES-256-GCM 解密，IV = SHA-256(key) 的前 12 字节
    4. 明文是 gzip，解压后是 JSON，顶层是该清单的全部模型变体

清单是**变体**粒度：同一个模型可能有多个变体（如 ``-high``、``-non-reasoning``），
各自有独立的 ``id`` 与 ``outputSpeed``。取数按 ``id`` 与评测接口条目对齐，
所以三项数据与该行分数来自同一个变体。
"""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import zlib
from collections import Counter
from dataclasses import dataclass

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
except ImportError:  # pragma: no cover
    AESGCM = None  # 缺依赖时在 decrypt() 里给出可执行的提示


class ManifestError(RuntimeError):
    """清单引用缺失、冲突，或密文无法解密 / 解压 / 解析。消息只陈述观察到的事实。"""


@dataclass(frozen=True)
class ManifestRef:
    """页面给出的清单引用。key 是十六进制字符串，解密时按 32 字节（AES-256）使用。"""

    path: str
    key: str


# 内嵌数据已被 scraper._inflate() 还原成普通 JSON 文本，这里按普通引号匹配。
_REF_RE = re.compile(r'"manifest":\{"path":"([^"]+)","key":"([^"]+)"\}')


def read_ref(text: str) -> ManifestRef:
    """从页面内嵌数据里读清单引用。一个页面应当只有一份；读不到或多份都直接报错。"""
    found = sorted(set(_REF_RE.findall(text or "")))
    if not found:
        raise ManifestError("页面内嵌数据里没有 manifest 引用（AA 页面结构可能已变更）")
    if len(found) > 1:
        listed = "、".join(p for p, _ in found)
        raise ManifestError(f"页面里出现 {len(found)} 份不同的 manifest 引用：{listed}")
    path, key = found[0]
    return ManifestRef(path=path, key=key)


def decrypt(blob: bytes, key_hex: str) -> bytes:
    """AES-256-GCM 解密。IV 取 key 的 SHA-256 前 12 字节，认证标签随密文一起给出。"""
    if AESGCM is None:
        raise ManifestError("缺少 cryptography，请执行: python -m pip install cryptography")
    try:
        key = bytes.fromhex(key_hex)
    except ValueError:
        raise ManifestError("manifest 的 key 不是十六进制字符串") from None
    if len(key) != 32:
        raise ManifestError(f"manifest 的 key 长度为 {len(key)} 字节，不是 AES-256 所需的 32 字节")
    iv = hashlib.sha256(key).digest()[:12]
    try:
        return AESGCM(key).decrypt(iv, blob, None)
    except Exception as e:  # 认证失败 / 密文被截断
        raise ManifestError(f"清单解密失败（{type(e).__name__}），key 与文件可能不匹配") from e


def parse_speeds(blob: bytes, ref: ManifestRef) -> dict[str, float]:
    """密文 -> 变体 id -> 输出速度（token/秒）。没有该字段的变体不在结果里。"""
    try:
        payload = json.loads(gzip.decompress(decrypt(blob, ref.key)))
    except ManifestError:
        raise
    except (OSError, EOFError, zlib.error) as e:  # BadGzipFile 是 OSError 的子类
        raise ManifestError(f"清单明文不是可解压的 gzip（{type(e).__name__}）") from e
    except json.JSONDecodeError as e:
        raise ManifestError(f"清单解压后不是合法 JSON（{e}）") from e

    if not isinstance(payload, list) or not payload:
        raise ManifestError(f"清单顶层不是非空数组（实际是 {type(payload).__name__}，AA 清单结构可能已变更）")
    bad = [i for i, m in enumerate(payload) if not isinstance(m, dict) or not m.get("id")]
    if bad:
        raise ManifestError(f"清单里有 {len(bad)} 条变体缺少 id，无法与评测接口条目对齐")
    dup = sorted(i for i, n in Counter(m["id"] for m in payload).items() if n > 1)
    if dup:
        raise ManifestError(f"清单里有 {len(dup)} 个重复的变体 id，无法按 id 定位：{dup[:5]}")

    speeds: dict[str, float] = {}
    for m in payload:
        v = m.get("outputSpeed")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
            speeds[m["id"]] = float(v)
    return speeds

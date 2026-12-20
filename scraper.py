#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
scraper.py — 从 Artificial Analysis 抓取模型评测数据

用法：
    python scraper.py                    # 走代理抓取（默认）
    python scraper.py --allow-degraded   # 抓取失败时用上次成功的快照出页（会标注降级）
    python scraper.py --no-proxy         # 不走代理（境外网络直连时用）
    python scraper.py --check            # 只检查代理端口是否可用

输出：
    data/raw.json        原始值 + 归一化后的 0–100 分值（含缺失标记、任务数、告警）
    data/last_good.json  最近一次成功抓取的快照（--allow-degraded 时回退用）

数据入口：
  * 模型数据一律取自 **AA 的评测接口** ``/api/evaluations/{slug}/models``：每个评测一个
    明文 JSON 接口，返回该评测下全部模型变体（含分数）。取哪个接口、读条目里哪个字段，
    统一由 bench.py 的条目声明（``Bench.api`` / ``Bench.field``）。
  * 任务数写在 bench.py 的条目里（与 slug@version 绑定）。
  * /models 页用于发布目录（名字 -> slug 解析）与站点版本描述巡检；目录本身在该页
    引用的清单里（见 manifest.parse_models）。
  * 输出速度取自加密清单：从 ``source.manifest_page`` 读引用后下载解密（见 manifest.py），
    按变体 id 与接口条目对齐。

设计要点：
  * AA 页面是 Next.js SSR，数据压在内嵌的 self.__next_f.push 里，requests 即可解析。
  * 抓取失败默认不产出任何文件，以免旧数据覆盖已发布的页面；
    只有显式加 --allow-degraded 才回退到 data/last_good.json。
  * 配置里未匹配到 AA 模型时，该项按 0 处理并写告警，不中断流程。
"""
from __future__ import annotations

import argparse
import base64
import os
import difflib
import json
import re
import socket
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

try:
    import requests
except ImportError:  # pragma: no cover
    print("[错误] 缺少 requests，请执行：python -m pip install requests")
    raise SystemExit(1)

import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

import bench  # noqa: E402
import manifest  # noqa: E402

# wcwidth 与 tabulate 都可用时启用 tabulate 渲染表格。
try:
    import wcwidth  # noqa: F401
    from tabulate import tabulate
except ImportError:
    tabulate = None

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_PATH = DATA_DIR / "raw.json"
LAST_GOOD = DATA_DIR / "last_good.json"


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
class ProxyError(RuntimeError):
    """代理端口不可用。"""


class ScrapeError(RuntimeError):
    """页面抓取/解析失败。"""


class BenchError(RuntimeError):
    """评测口径不可用（如字段命中为 0）。消息只陈述观察到的事实。"""


def log(msg: str = "") -> None:
    print(msg, flush=True)


def load_config() -> dict:
    with open(ROOT / "config.json", "r", encoding="utf-8") as f:
        return json.load(f)


LOCAL_CFG = ROOT / "config.local.json"


def _host_port(url: str) -> tuple[str | None, int | None]:
    """从代理地址取 (host, port)。

    没写 scheme 的（如 127.0.0.1:10709）按 http 解析；没写 port 时取该 scheme 的默认端口，
    与实际连接所用的端口一致。取不出可用地址时两项都为 None。
    """
    raw = url if "://" in url else "http://" + url
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:  # 端口不是数字、host 里带非法字符等
        return None, None
    if not parts.hostname:
        return None, None
    return parts.hostname, port if port is not None else (443 if parts.scheme == "https" else 80)


def resolve_proxy() -> dict:
    """代理配置的解析顺序：环境变量 AMR_PROXY > config.local.json。

    代理配置只放在本机：地址写在 config.local.json（已列入 .gitignore）或环境变量里。
    设置环境变量后即使用该代理，enabled 强制为 true。

    host 与 port 从 url 解析，代理不必在本机（局域网共享、公司网关、远程 VPS 均可）：
    url 可以不写 scheme（按 http 解析），不写 port 时取该 scheme 的默认端口。
    """
    p: dict = {}

    if LOCAL_CFG.exists():
        try:
            local = json.loads(LOCAL_CFG.read_text(encoding="utf-8"))
            p.update(local.get("proxy") or {})
        except (OSError, json.JSONDecodeError):
            pass

    # 环境变量优先级最高，可临时覆盖本机配置（换端口、切线路）
    env = os.environ.get("AMR_PROXY")
    if env:
        p.update({"enabled": True, "url": env})

    url = (p.get("url") or "").strip()
    if url:
        p["url"] = url
        p["host"], p["port"] = _host_port(url)
    else:
        p["url"], p["host"], p["port"] = None, None, None
    p.setdefault("enabled", True)
    return p


def addr_text(p: dict) -> str:
    """代理地址的展示形式：解析出的 host:port，解析不出就退回原 url。"""
    if p.get("host") and p.get("port"):
        return f"{p['host']}:{p['port']}"
    return p.get("url") or "未配置"


def check_proxy(timeout: float = 2.0) -> bool:
    """探测代理地址的 host:port 是否可连。未配置或未启用时返回 False。"""
    p = resolve_proxy()
    if not p.get("enabled", True) or not p.get("host") or not p.get("port"):
        return False
    try:
        with socket.create_connection((p["host"], int(p["port"])), timeout=timeout):
            return True
    except OSError:
        return False


def proxies_of() -> dict | None:
    """requests 用的代理映射。未配置或未启用时返回 None。"""
    p = resolve_proxy()
    if not p.get("enabled", True) or not p.get("url"):
        return None
    return {"http": p["url"], "https": p["url"]}


def proxy_problem() -> str | None:
    """代理不可用的原因，一句话，可直接打印；代理可用时返回 None。

    三种情形分别提示：未配置地址、已配置但未启用、已启用但连不上。
    """
    p = resolve_proxy()
    if not p.get("url"):
        return "未配置代理：在 config.local.json 的 proxy.url 填入地址，或设置环境变量 AMR_PROXY"
    if not p.get("enabled", True):
        return f"代理已配置但未启用：{p['url']}（config.local.json 的 proxy.enabled 为 false）"
    if not check_proxy():
        return (f"代理已启用但连不上：{addr_text(p)}"
                "（确认该地址上的代理服务在运行，且地址、端口与其一致）")
    return None


LOGO_INDEX = ROOT / "assets" / "logos.json"
MIME = {
    "svg": "image/svg+xml", "png": "image/png",
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
}


def sync_logos(cfg: dict, creators: dict[str, str], verbose: bool = False) -> dict:
    """下载缺失的厂商 logo，缓存为 data URI（离线可用）。creators 是 slug -> logo 路径的映射。"""
    index: dict = {}
    if LOGO_INDEX.exists():
        try:
            index = json.loads(LOGO_INDEX.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            index = {}

    todo = {k: v for k, v in creators.items() if v and k not in index}
    if not todo:
        return index

    session = _session(cfg, use_proxy=True)
    base = cfg["source"]["base_url"].rstrip("/")
    added = 0
    for slug, path in todo.items():
        url = base + path
        try:
            r = session.get(url, timeout=25, verify=False)
            if r.status_code == 200 and r.content:
                ext = path.rsplit(".", 1)[-1].lower()
                mime = MIME.get(ext, "image/svg+xml")
                index[slug] = f"data:{mime};base64," + base64.b64encode(r.content).decode()
                added += 1
        except requests.RequestException:
            continue

    if added:
        LOGO_INDEX.parent.mkdir(parents=True, exist_ok=True)
        LOGO_INDEX.write_text(json.dumps(index, ensure_ascii=False, indent=0), encoding="utf-8")
        if verbose:
            log(f"  已缓存 {added} 个厂商 logo")
    return index


def norm(text: str) -> str:
    """名字归一化：只保留小写字母与数字。例如“GPT-6.2 Astra” -> “gpt62astra”。"""
    return re.sub(r"[^a-z0-9]+", "", (text or "").lower())


def dig(obj, path: str):
    """按 'a.b.c' 取嵌套字段，缺失返回 None。"""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
        if cur is None:
            return None
    return cur


def _num(v):
    """只认数值；bool 和其他类型一律视为缺失。"""
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# --------------------------------------------------------------------------- #
# 抓取 + 解析
# --------------------------------------------------------------------------- #
def _session(cfg: dict, use_proxy: bool) -> requests.Session:
    s = requests.Session()
    # 关键：关闭环境变量代理继承，否则系统里残留的 HTTP_PROXY 会和显式代理冲突（表现为 502 tunnel failed）
    s.trust_env = False
    s.headers.update(
        {
            "User-Agent": cfg["source"].get("user_agent", "Mozilla/5.0"),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    if use_proxy:
        px = proxies_of()
        if px:
            s.proxies.update(px)
    return s


def _inflate(raw: str) -> str:
    """把 self.__next_f 的分片拼成一段可解析文本。"""
    chunks = re.findall(r"self\.__next_f\.push\(\[1,(\"(?:[^\"\\]|\\.)*\")\]\)", raw)
    if not chunks:
        return ""
    out = []
    for c in chunks:
        try:
            out.append(json.loads(c))
        except json.JSONDecodeError:
            out.append(c[1:-1].encode("utf-8", "ignore").decode("unicode_escape", "ignore"))
    return "".join(out)


def _request(cfg: dict, session: requests.Session, path: str, accept) -> requests.Response:
    """带重试的 GET。accept(response) 决定这次响应是否可用；重试用尽后抛 ScrapeError。"""
    base = cfg["source"]["base_url"].rstrip("/")
    url = base + path
    timeout = cfg["source"].get("timeout", 45)
    retries = int(cfg["source"].get("retries", 2))
    last = None
    for attempt in range(1, retries + 2):
        try:
            r = session.get(url, timeout=timeout, verify=False)
            if accept(r):
                return r
            last = f"HTTP {r.status_code} / {len(r.content)} bytes"
        except requests.RequestException as e:
            last = f"{type(e).__name__}：{e}"
        if attempt <= retries:
            log(f"  [重试 {attempt}/{retries}] {url} -> {last}")
            time.sleep(1.5 * attempt)
    raise ScrapeError(f"抓取失败 {url}：{last}")


def fetch_page(cfg: dict, session: requests.Session, path: str) -> str:
    """抓一个页面，返回 HTML 文本。响应过小说明拿到的是错误页，按失败处理。"""
    r = _request(cfg, session, path, lambda x: x.status_code == 200 and len(x.text) > 50_000)
    return r.text


def fetch_json(cfg: dict, session: requests.Session, path: str):
    """抓一个 JSON 接口，只校验状态码与是否为空。"""
    r = _request(cfg, session, path, lambda x: x.status_code == 200 and bool(x.content))
    try:
        return r.json()
    except ValueError as e:
        raise ScrapeError(f"{path} 返回的不是合法 JSON（{e}）") from e


def fetch_bytes(cfg: dict, session: requests.Session, path: str) -> bytes:
    """抓一个静态资源（清单密文），只校验状态码与是否为空。"""
    r = _request(cfg, session, path, lambda x: x.status_code == 200 and bool(x.content))
    return r.content


# --------------------------------------------------------------------------- #
# 加密清单：输出速度与发布目录
# --------------------------------------------------------------------------- #
def fetch_output_speeds(cfg: dict, session: requests.Session,
                        verbose: bool = False) -> dict[str, float]:
    """读清单引用 -> 下载 -> 解密，返回变体 id -> 输出速度（token/秒）。

    引用只能从页面现读：path 带哈希、key 随之变化，写死会拿到过期或错配的文件。
    """
    path = (cfg["source"].get("manifest_page") or "").strip()
    if not path.startswith("/"):
        raise ScrapeError("config.json 的 source.manifest_page 未配置（应形如 /leaderboards/models）")
    if verbose:
        log(f"-> 拉取 {cfg['source']['base_url'].rstrip('/')}{path} ...")
    ref = manifest.read_ref(_inflate(fetch_page(cfg, session, path)))
    if verbose:
        log(f"-> 拉取清单 {ref.path} ...")
    speeds = manifest.parse_speeds(fetch_bytes(cfg, session, ref.path), ref)
    if verbose:
        log(f"  清单含 {len(speeds)} 个带输出速度的模型变体")
    return speeds


def _group_releases(models: list[dict]) -> list[dict]:
    """发布目录的变体列表 -> release 粒度（slug / name / releaseDate / deprecated / creator）。

    同一个 release 的多个变体日期一致，取任一非空值；变体被标记为废弃，
    或其 release.deprecatedTo 非空，都算该 release 已废弃。
    """
    out: dict[str, dict] = {}
    for m in models:
        rel = m.get("release") or {}
        slug = rel.get("slug")
        if not slug:
            continue
        rec = out.get(slug)
        if rec is None:
            rec = out[slug] = {
                "slug": slug,
                "name": rel.get("name"),
                "releaseDate": None,
                "deprecated": False,
                "creator": {},
            }
        rec["releaseDate"] = rec["releaseDate"] or m.get("releaseDate")
        if not rec["creator"]:
            rec["creator"] = m.get("creator") or {}
        if m.get("deprecated") or rel.get("deprecatedTo"):
            rec["deprecated"] = True
    return list(out.values())


def fetch_releases(cfg: dict, session: requests.Session, text: str,
                   verbose: bool = False) -> list[dict]:
    """从 /models 页引用的清单里取发布目录。text 是该页已还原的内嵌数据。

    页面会引用多份结构不同的清单，按“能否解成 {"models": [...]}”逐个试，
    取第一份可用的；都解不开就把各自的失败原因一并报出。
    """
    refs = manifest.read_refs(text)
    problems: list[str] = []
    for ref in refs:
        try:
            models = manifest.parse_models(fetch_bytes(cfg, session, ref.path), ref)
        except manifest.ManifestError as e:
            problems.append(f"  {ref.path}: {e}")
            continue
        if verbose:
            log(f"  发布目录 {ref.path}：{len(models)} 个变体")
        return _group_releases(models)
    raise ScrapeError("页面引用的清单里没有发布目录（AA 页面结构可能已变更）：\n"
                      + "\n".join(problems))


# --------------------------------------------------------------------------- #
# 评测接口：每个评测一个明文 JSON，返回该评测下的全部模型变体
# --------------------------------------------------------------------------- #
def fetch_eval_models(cfg: dict, session: requests.Session, api_slug: str,
                      verbose: bool = False) -> dict[str, dict]:
    """拉取一个评测接口，返回 slug -> 该评测的条目对象（变体粒度）。"""
    path = f"/api/evaluations/{api_slug}/models"
    payload = fetch_json(cfg, session, path)
    if not isinstance(payload, list) or not payload:
        raise ScrapeError(f"{path} 没有返回模型列表（AA 接口结构可能已变更）")

    by_slug: dict[str, dict] = {}
    for m in payload:
        if not isinstance(m, dict) or not m.get("slug"):
            raise ScrapeError(f"{path} 里有条目缺少 slug")
        by_slug[m["slug"]] = m
    if verbose:
        log(f"  {api_slug}: {len(by_slug)} 个模型变体")
    return by_slug


def fetch_bench_entries(cfg: dict, session: requests.Session,
                        verbose: bool = False) -> dict[str, dict[str, dict]]:
    """拉取 bench.fetch_targets() 里每个条目的数据，返回条目 id -> (slug -> 条目对象)。

    同一个接口只拉一次（PersonalityBench 的两个条目共用一个接口）。
    """
    by_api: dict[str, dict[str, dict]] = {}
    out: dict[str, dict[str, dict]] = {}
    for b in bench.fetch_targets():
        if b.api not in by_api:
            if verbose:
                log(f"-> 拉取评测接口 {b.api} ...")
            by_api[b.api] = fetch_eval_models(cfg, session, b.api, verbose=verbose)
        out[b.id] = by_api[b.api]
    return out


def known_slugs(entries: dict[str, dict[str, dict]]) -> set[str]:
    """本次拉到的所有评测数据里出现过的 slug（“这个模型有没有评测数据”的判据）。"""
    out: set[str] = set()
    for objects in entries.values():
        out.update(objects)
    return out


# --------------------------------------------------------------------------- #
# 名字 -> AA slug 解析
# --------------------------------------------------------------------------- #
def candidates(cfg_model: dict, releases: list[dict]) -> list[dict]:
    """列出所有可能匹配的 AA 发布版本（含废弃标记与发布日期）。"""
    key = norm(cfg_model["name"])
    if not key:
        return []

    out = []
    for r in releases:
        rn = norm(r.get("name", ""))
        if not rn:
            continue
        if rn == key:
            kind, score = "exact", 1.0
        elif rn.startswith(key):
            kind, score = "prefix", 0.95
        else:
            similarity = difflib.SequenceMatcher(None, key, rn).ratio()
            if similarity < 0.88:
                continue
            kind, score = "fuzzy", round(similarity, 3)
        out.append(
            {
                "slug": r["slug"],
                "name": r.get("name"),
                "date": r.get("releaseDate") or "",
                "deprecated": bool(r.get("deprecated")),
                "kind": kind,
                "confidence": round(score, 2),
                "key": key,
            }
        )
    order = {"exact": 0, "prefix": 1, "fuzzy": 2}
    out.sort(key=lambda c: (order[c["kind"]], c["deprecated"], -c["confidence"], c["date"]), reverse=False)
    out.sort(key=lambda c: (order[c["kind"]], c["deprecated"], -c["confidence"]))
    return out


def _is_date_sibling(c: dict) -> bool:
    """“DeepSeek V4.1 Flash 1017”相对“DeepSeek V4.1 Flash”多出的后缀为纯数字日期 -> 视为同一模型的迭代。"""
    rn = norm(c.get("name", ""))
    k = c.get("key", "")
    return bool(k) and rn.startswith(k) and rn[len(k):].isdigit()


def resolve_slug(cfg_model: dict, releases: list[dict], known: set[str]) -> dict:
    """解析到具体 AA 版本。返回 slug/name/confidence/kind/note/deprecated/release_date/has_data。

    known 是本次拉到的评测数据里出现过的 slug；“有没有数据”以它为准，
    省去再抓详情页确认。
    """
    name = cfg_model["name"]

    if cfg_model.get("aa_slug"):
        slug = cfg_model["aa_slug"]
        meta = next((r for r in releases if r["slug"] == slug), {})
        note = None
        if meta.get("deprecated"):
            note = (
                f"手工指定的“{meta.get('name', slug)}”在 AA 已标记为废弃"
                f"（{meta.get('releaseDate') or '日期未知'}），数据仍可用，但已非现役版本"
            )
        return {
            "slug": slug,
            "name": meta.get("name", slug),
            "confidence": 1.0,
            "kind": "pinned",
            "deprecated": bool(meta.get("deprecated")),
            "release_date": meta.get("releaseDate"),
            "has_data": slug in known,
            "note": note,
        }

    cands = candidates(cfg_model, releases)
    if not cands:
        # 未匹配时报告最相近名称的相似度。
        key = norm(name)
        best = 0.0
        for r in releases:
            similarity = difflib.SequenceMatcher(None, key, norm(r.get("name", ""))).ratio()
            best = max(best, similarity)
        return {"slug": None, "name": None, "confidence": round(best, 2), "kind": "none",
                "deprecated": False, "release_date": None, "has_data": False, "note": None}

    primary = cands[0]
    chosen = primary
    note = None

    # 优先级：有评测数据 > 未废弃 > 名称精确 > 发布更新
    # （AA 上存在同名却无数据的条目，故以“有数据”为第一优先级）
    with_data = [c for c in cands if c["slug"] in known]
    live_data = [c for c in with_data if not c["deprecated"]]
    if live_data:
        if primary["slug"] not in known or primary["deprecated"]:
            newer = sorted([c for c in live_data if _is_date_sibling(c)], key=lambda c: c["date"], reverse=True)
            if newer:
                chosen = newer[0]
                note = (
                    f"同名版本“{primary['name']}”（{primary['date'] or '日期未知'}）已废弃或无评测数据，"
                    f"自动改用最新迭代“{chosen['name']}”（{chosen['date']}）"
                )
    elif with_data:
        chosen = sorted(with_data, key=lambda c: (c["kind"] != "exact", c["date"]), reverse=False)[0]
        if chosen["deprecated"] and not note:
            note = f"“{chosen['name']}”已标记为废弃，但同名条目中只有它带评测数据"
    elif [c for c in cands if not c["deprecated"]]:
        chosen = sorted([c for c in cands if not c["deprecated"]], key=lambda c: c["date"], reverse=True)[0]
        note = f"该模型暂无评测数据，已匹配“{chosen['name']}”，各维度按缺失处理"

    if chosen["kind"] in ("prefix", "fuzzy") and note is None:
        note = f"按{'前缀' if chosen['kind'] == 'prefix' else '模糊'}匹配到“{chosen['name']}”，如有误，请在 config.json 中指定 aa_slug"
    if chosen["deprecated"] and note is None:
        note = f"匹配到“{chosen['name']}”，该条目已标记为废弃，建议改用最新迭代"

    return {
        "slug": chosen["slug"],
        "name": chosen["name"],
        "confidence": chosen["confidence"],
        "kind": chosen["kind"],
        "deprecated": chosen["deprecated"],
        "release_date": chosen["date"] or None,
        "has_data": chosen["slug"] in known,
        "note": note,
    }


# --------------------------------------------------------------------------- #
# 评测版本
# --------------------------------------------------------------------------- #
def detect_index_version(text: str) -> str | None:
    """站点 Index 的版本号，仅用于页头展示；解析不到就不写。"""
    m = re.search(r"Intelligence Index v([\d.]+)", text)
    return m.group(1) if m else None


# --------------------------------------------------------------------------- #
# 分值换算
# --------------------------------------------------------------------------- #
def to_percent(value, scale: str, universe: list[float] | None = None,
               ref_elo: float | None = None):
    """原始值 -> 0–100。scale 取值：fraction / percent / elo_div20 / elo_percentile

    elo_div20 若给了 ref_elo，则换算成“相对参照模型的胜率”。
    """
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None

    if scale == "fraction":
        return round(v * 100, 2) if v <= 1.0 else round(v, 2)
    if scale == "percent":
        return round(v, 2)
    if scale == "elo_div20":
        if ref_elo is not None:
            return round(bench.win_prob(v, ref_elo), 2)
        return round(v / 20.0, 2)
    if scale == "elo_percentile":
        pool = [x for x in (universe or []) if x is not None]
        if not pool:
            return None
        below = sum(1 for x in pool if x < v)
        return round(below / max(len(pool) - 1, 1) * 100, 2)
    return round(v, 2)


def load_elo_refs(entries: dict[str, dict[str, dict]]) -> dict[str, float]:
    """读取 bench.ELO_REFS 里各参照模型当次的 Elo。

    参照模型默认就在清单里；缺一个就中止——那一维没有零点，也就没有刻度。
    """
    refs: dict[str, float] = {}
    problems: list[str] = []
    for key, slug in bench.ELO_REFS.items():
        spec = bench.active(key)
        obj = (entries.get(spec.id) or {}).get(slug)
        v = dig(obj, spec.field) if obj else None
        if isinstance(v, (int, float)):
            refs[key] = float(v)
        else:
            problems.append(f"  {key}：参照 {slug}（接口 {spec.api} 字段 {spec.field}）取不到 Elo")
    if problems:
        raise BenchError("Elo 参照模型不可用，本次不产出：\n" + "\n".join(problems))
    return refs


def build_scores(cfg: dict, entries: dict[str, dict[str, dict]], releases: list[dict],
                 warnings: list[str], elo_refs: dict[str, float] | None = None,
                 speeds: dict[str, float] | None = None) -> dict:
    """把配置里的模型逐个映射到 AA 条目，按 bench.SLOTS 逐槽位抽取指标。

    每个槽位只读它自己那个评测接口的条目，只读当前启用条目的字段；取不到即视为缺失。

    speeds 是变体 id -> 输出速度（见 fetch_output_speeds）。
    """
    rel_by_slug = {r["slug"]: r for r in releases}
    known = known_slugs(entries)

    result = {}
    for cm in cfg["models"]:
        name = cm["name"]
        match = resolve_slug(cm, releases, known)
        slug = match["slug"]
        record = {
            "name": name,
            "aa_slug": slug,
            "aa_name": match["name"],
            "match_confidence": match["confidence"],
            "match_kind": match["kind"],
            "creator": creator_of(entries, slug) or (rel_by_slug.get(slug) or {}).get("creator") or {},
            "release_date": match["release_date"],
            "deprecated": match["deprecated"],
            "metrics": {},
            "missing": [],
        }
        if match["note"]:
            warnings.append(f"{name}：{match['note']}")

        if slug and slug not in known:
            warnings.append(f"{name}：本次拉取的评测数据里没有“{match['name']}”（{slug}）")

        for slot in bench.SLOTS:
            spec = bench.active(slot.key)
            obj = (entries.get(spec.id) or {}).get(slug) if slug else None
            raw = None
            if obj:
                v = dig(obj, spec.field)
                if isinstance(v, (int, float)):
                    raw = v
            pct = to_percent(raw, spec.scale, ref_elo=(elo_refs or {}).get(slot.key))
            if raw is None:
                record["missing"].append(slot.key)
                warnings.append(f"{name}：缺少 {slot.label}（{spec.id}）数据，按 0 计入")
            record["metrics"][slot.key] = {
                "raw": raw,
                "value": pct if pct is not None else 0.0,
                "field": spec.field,
                "scale": spec.scale,
                "missing": raw is None,
            }

        record["usage"] = build_usage(entries, slug, speeds or {})

        if not slug:
            warnings.append(
                f"{name}：在 Artificial Analysis 未找到对应模型（最高模糊相似度 {match['confidence']}），全部维度按 0 计入"
            )
        result[name] = record
    return result


# --------------------------------------------------------------------------- #
# 三项数据（成本 / 输出 token / 耗时）的原始量
# --------------------------------------------------------------------------- #
# 只存接口条目里的原始数值，换算与汇总在 calculator.py；字段名由 bench.py 统一声明。


def creator_of(entries: dict[str, dict[str, dict]], slug: str | None) -> dict:
    """评测接口条目里的厂商信息（含主题色，发布目录里没有颜色）。

    同一 slug 在各接口里的厂商信息一致，取第一个有值的即可。
    """
    if not slug:
        return {}
    for slot in bench.SLOTS:
        obj = (entries.get(bench.active(slot.key).id) or {}).get(slug)
        creator = (obj or {}).get("creator")
        if isinstance(creator, dict) and creator:
            return creator
    return {}


def build_usage(entries: dict[str, dict[str, dict]], slug: str | None,
                speeds: dict[str, float]) -> dict[str, dict]:
    """按 bench.USAGE_SLOTS 抽取三项数据的原始量，返回槽位 -> 原始量。

    token 与缓存 token 读的是该槽位分数所用的同一个条目对象；
    单价与输出速度按该条目的变体 id 去取，取不到时留 None。
    """
    if not slug:
        return {}

    price_spec = bench.active(bench.PRICE_SLOT)
    price_by_id = {
        obj["id"]: obj
        for obj in (entries.get(price_spec.id) or {}).values()
        if isinstance(obj, dict) and obj.get("id")
    }

    out: dict[str, dict] = {}
    for key in bench.USAGE_SLOTS:
        spec = bench.active(key)
        obj = (entries.get(spec.id) or {}).get(slug)
        if not isinstance(obj, dict):
            continue
        variant_id = obj.get("id")
        price_obj = price_by_id.get(variant_id) if variant_id else None

        tokens = obj.get("tokenCounts")
        cache = obj.get("evalCacheTokens")
        row: dict = {"variant_id": variant_id, "entry": spec.id}
        for f in bench.USAGE_TOKEN_FIELDS:
            row[f] = _num(tokens.get(f)) if isinstance(tokens, dict) else None
        for f in bench.USAGE_CACHE_FIELDS:
            row[f] = _num(cache.get(f)) if isinstance(cache, dict) else None
        for f in bench.USAGE_PRICE_FIELDS:
            row[f] = _num(price_obj.get(f)) if isinstance(price_obj, dict) else None
        row["outputSpeed"] = speeds.get(variant_id) if variant_id else None
        out[key] = row
    return out


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def save_snapshot(payload: dict) -> None:
    """抓取成功后保存一份快照，供 --allow-degraded 回退时使用。"""
    DATA_DIR.mkdir(exist_ok=True)
    with open(LAST_GOOD, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def build_from_snapshot(cfg: dict, reason: str) -> dict:
    """用上一次成功的快照出页（仅 --allow-degraded 时调用）。"""
    if not LAST_GOOD.exists():
        raise ScrapeError("没有可用的历史快照（data/last_good.json 不存在），需要先成功抓取一次")

    snapshot = json.loads(LAST_GOOD.read_text(encoding="utf-8"))
    snap_models = snapshot.get("models") or {}
    snap_time = (snapshot.get("meta") or {}).get("fetched_at", "未知时间")

    models, warnings = {}, [f"降级：数据来自 {snap_time} 的快照，原因：{reason}"]
    snap_meta = snapshot.get("meta") or {}
    snap_versions = snap_meta.get("bench_versions") or {}
    for family, ver in bench.versions().items():
        if family in snap_versions and snap_versions[family] != ver:
            warnings.append(
                f"快照口径 {family} {snap_versions[family]}，当前口径 {family} {ver}，两者不同"
            )
    for cm in cfg["models"]:
        name = cm["name"]
        src = snap_models.get(name)
        if not src:
            # 快照里没有这个模型（例如本次新增），按 0 计入并提示
            warnings.append(f"{name}：快照中没有该模型（可能是新增），全部维度按 0 计入")
            src = {"metrics": {}, "missing": [s.key for s in bench.SLOTS]}

        src_metrics = src.get("metrics") or {}
        rec = {
            "name": name,
            "aa_slug": src.get("aa_slug"),
            "aa_name": src.get("aa_name"),
            "match_confidence": src.get("match_confidence", 0.0),
            "match_kind": src.get("match_kind"),
            "creator": src.get("creator") or {},
            "metrics": {},
            "missing": [],
        }
        for slot in bench.SLOTS:
            spec = bench.active(slot.key)
            m = src_metrics.get(slot.key) or {}
            raw = m.get("raw")
            if raw is None:
                rec["missing"].append(slot.key)
                warnings.append(f"{name}：快照缺少 {slot.label}，按 0 计入")
            rec["metrics"][slot.key] = {
                "raw": raw,
                "value": m.get("value") if raw is not None else 0.0,
                "field": m.get("field"),
                "scale": m.get("scale", spec.scale),
                "missing": raw is None,
            }
        # 三项原始量原样带入
        rec["usage"] = src.get("usage") or {}
        models[name] = rec

    return {
        "meta": {
            "fetched_at": snap_time,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "source": "data/last_good.json",
            "degraded": True,
            "degraded_reason": reason,
            "bench_versions": snap_meta.get("bench_versions", {}),
            "task_counts": bench.task_counts(),
            "warnings": warnings,
        },
        "models": models,
    }


def check_active_fields(entries: dict[str, dict[str, dict]]) -> None:
    """当前口径的字段若在它自己的评测数据里命中 0，说明这一列取不到任何值。

    只陈述命中情况；原因可能是字段改名、代码笔误或评测下线等。
    """
    problems: list[str] = []
    for slot in bench.SLOTS:
        spec = bench.active(slot.key)
        objects = entries.get(spec.id) or {}
        hit, total, siblings = bench.coverage(objects, spec.field)
        if hit:
            continue
        line = f"  {slot.key}：{spec.id}，接口 {spec.api}，字段 {spec.field}，命中 0/{total}"
        if siblings:
            line += "；同前缀字段命中：" + "、".join(f"{k} {v}/{total}" for k, v in siblings.items())
        problems.append(line)
    if problems:
        raise BenchError("以下槽位在当前口径下命中 0，本次不产出：\n" + "\n".join(problems))


def fetch_catalog(cfg: dict, use_proxy: bool = True) -> tuple[list[dict], set[str]]:
    """拉取模型目录，返回（发布列表、有评测数据的 slug 集合）。供 update.py 校验模型名使用。

    发布目录来自 /models 页引用的清单（名字解析用），“有没有数据”以本次拉到的评测数据为准。
    """
    session = _session(cfg, use_proxy)
    text = _inflate(fetch_page(cfg, session, cfg["source"]["list_path"]))
    releases = fetch_releases(cfg, session, text)
    return releases, known_slugs(fetch_bench_entries(cfg, session))


def scrape(cfg: dict, use_proxy: bool = True, verbose: bool = True) -> dict:
    """抓取 + 解析，返回 raw 结构（不写盘）。失败抛 ScrapeError / BenchError。"""
    bench.validate()
    session = _session(cfg, use_proxy)
    src = cfg["source"]

    if verbose:
        log(f"-> 拉取 {src['base_url']}{src['list_path']} ...")
    text = _inflate(fetch_page(cfg, session, src["list_path"]))
    if not text:
        raise ScrapeError("页面内嵌数据为空（可能被反爬或页面结构变更）")

    releases = fetch_releases(cfg, session, text, verbose=verbose)
    if verbose:
        log(f"  共 {len(releases)} 个 release")

    # 每个评测一个接口：拉当前启用的条目，以及注册表内可能更新的同族条目（供版本巡检）
    entries = fetch_bench_entries(cfg, session, verbose=verbose)
    task_counts = bench.task_counts()
    if verbose and task_counts:
        log("  任务数（bench.py 记录）：" + "、".join(f"{k} {v}" for k, v in task_counts.items()))

    # 输出速度只在加密清单里，取不到就按抓取失败处理：页面缺一整列不如不产出
    speeds = fetch_output_speeds(cfg, session, verbose=verbose)

    warnings: list[str] = []
    elo_refs = load_elo_refs(entries)
    check_active_fields(entries)
    models = build_scores(cfg, entries, releases, warnings, elo_refs=elo_refs, speeds=speeds)

    versions = bench.versions()
    index_ver = detect_index_version(text)
    if index_ver:
        versions = {"index": index_ver, **versions}
    focus = {rec["aa_slug"] for rec in models.values() if rec.get("aa_slug")}
    warnings.extend(bench.audit(text, entries, focus))

    meta = {
        "fetched_at": datetime.now().isoformat(timespec="seconds"),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "source": f"{src['base_url']}{src['list_path']}",
        "via_proxy": bool(proxies_of()),
        "universe_size": len(known_slugs(entries)),
        "eval_apis": sorted({bench.BENCHMARKS[bid].api for bid in entries}),
        "task_counts": task_counts,
        "bench_versions": versions,
        "elo_refs": {
            k: {"slug": bench.ELO_REFS[k], "elo": round(v, 2)}
            for k, v in elo_refs.items()
        },
        "degraded": False,
        "warnings": warnings,
    }
    return {"meta": meta, "models": models}


def write_raw(payload: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    with open(RAW_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def print_summary(payload: dict) -> None:
    m = payload["meta"]
    log("")
    log(f"数据来源：{m['source']}" + ("  [降级快照]" if m.get("degraded") else ""))
    log(f"抓取时间：{m['fetched_at']}")
    if m.get("task_counts"):
        log("任务数：" + "、".join(f"{k} {v}" for k, v in m["task_counts"].items()))
    log("")
    if tabulate is not None:
        headers = ["模型", *(s.code for s in bench.SLOTS), "匹配"]
        align = ["left", *(["right"] * len(bench.SLOTS)), "left"]
        rows = []
        for name, rec in payload["models"].items():
            cells = [f"{rec['metrics'][s.key]['value']:.1f}" for s in bench.SLOTS]
            flag = "OK" if not rec["missing"] else f"缺{len(rec['missing'])}项"
            rows.append([name, *cells, flag])
        log(tabulate(rows, headers=headers, tablefmt="pretty", colalign=align))
    else:
        log(f"{'模型':<22}" + "".join(f"{s.code:>9}" for s in bench.SLOTS) + "  匹配")
        log("-" * (24 + 9 * len(bench.SLOTS) + 6))
        for name, rec in payload["models"].items():
            cells = "".join(f"{rec['metrics'][s.key]['value']:>9.1f}" for s in bench.SLOTS)
            flag = "OK" if not rec["missing"] else f"缺{len(rec['missing'])}项"
            log(f"{name:<22}{cells}  {flag}")
    if m.get("warnings"):
        log("")
        log("告警：")
        for w in m["warnings"]:
            log(f"  ! {w}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="抓取 Artificial Analysis 模型评测数据")
    ap.add_argument("--allow-degraded", action="store_true",
                    help="抓取失败时用上次成功的快照出页（页面会标注降级）")
    ap.add_argument("--no-proxy", action="store_true", help="不使用代理直连")
    ap.add_argument("--check", action="store_true", help="只检查代理端口是否可用")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    cfg = load_config()

    if args.check:
        problem = proxy_problem()
        if problem:
            log(problem)
            return 3
        log(f"代理可用：{resolve_proxy()['url']}")
        return 0

    use_proxy = not args.no_proxy
    p = resolve_proxy()

    def fail(msg: str, hint: str = "") -> int:
        """抓取失败：默认不产出任何文件，保留上一次的页面；显式允许时才降级。"""
        log("=" * 70)
        log(f"[抓取失败] {msg}")
        if hint:
            log(f"  {hint}")
        if not args.allow_degraded:
            log("  未生成任何文件，上一次的页面保持原样。")
            log("  如确实要用旧快照出页，加 --allow-degraded（页面会标注降级）。")
            log("=" * 70)
            return 3
        try:
            payload = build_from_snapshot(cfg, msg)
        except ScrapeError as e:
            log(f"  [无法降级] {e}")
            log("=" * 70)
            return 3
        log("  已按 --allow-degraded 使用历史快照出页。")
        log("=" * 70)
        write_raw(payload)
        print_summary(payload)
        return 2

    if use_proxy and not p.get("url"):
        return fail(
            "没有配置代理",
            "在 config.local.json 写 {\"proxy\": {\"url\": \"http://127.0.0.1:<端口>\"}}，"
            "或设环境变量 AMR_PROXY；境外网络可 --no-proxy 直连",
        )

    if use_proxy and p.get("enabled", True) and not check_proxy():
        return fail(f"代理 {addr_text(p)} 连不上",
                    "确认该地址上的代理服务在运行，且地址、端口与 config.local.json 一致")

    try:
        payload = scrape(cfg, use_proxy=use_proxy, verbose=not args.quiet)
    except bench.ConfigError as e:
        log("=" * 70)
        log(f"[配置错误] {e}")
        log("  上一次的页面保持原样。")
        log("=" * 70)
        return 3
    except BenchError as e:
        log("=" * 70)
        log(f"[未产出] {e}")
        log("  上一次的页面保持原样。")
        log("=" * 70)
        return 3
    except manifest.ManifestError as e:
        return fail(str(e), "清单的引用 / 密文 / 结构可能已变更（见 manifest.py）")
    except ScrapeError as e:
        return fail(str(e), "可能是代理不通，或 AA 页面 / 接口结构变更")

    creators = {
        (rec.get("creator") or {}).get("slug"): (rec.get("creator") or {}).get("logo")
        for rec in payload["models"].values()
        if (rec.get("creator") or {}).get("slug")
    }
    sync_logos(cfg, creators, verbose=not args.quiet)

    write_raw(payload)
    save_snapshot(payload)
    print_summary(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())

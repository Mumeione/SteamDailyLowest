# -*- coding: utf-8 -*-
"""小黑盒游戏资料客户端（``api.xiaoheihe.cn``，2026-10-09 新增；2026-12-18 改批量接口）。

定位：**社区中文名**的补源 —— 官方中文名（Steam ``l=schinese``）缺位时，
给 ``tools/backfill_cn_names.py`` 取小黑盒的编辑/社区中文名。
只服务回填脚本；**日常管线（run.py / enrich）不发任何小黑盒请求**
（用户 2026-10-09 定案：daily 不等这个慢源，中文名只走回填）。

接口现状（实测结论唯一出处 docs/data-sources.md「小黑盒」）：
- 旧的 ``GET /game/web/get_game_detail/`` 已 404 → 停用；
- 现用**批量** ``GET /game/get_game_infos/?appids=<a,b,…>``：带 web 端签名字段
  （``_time`` + ``nonce`` + ``hkey`` + 公共 web 参数）即可，**免登录 / 免 cookie**；
  返回 ``result.base_infos[]``（每项 ``steam_appid`` + ``name``）；
- 签名算法来自官方 web bundle（见下方 :func:`hkey`），``tests/test_heybox.py``
  用真实抓包样本锁定，算法漂移时测试先红；
- ``name`` 对**没有中文译名**的游戏返回英文/日文原名 → 调用方必须过
  :func:`is_cn_name` 质量闸（含 CJK 汉字且不含假名）才算命中，否则就是把英文原名
  当「中文名」写进库。

⚠️ 非公开接口：无 SLA、无配额文档 → 宁慢勿封（回填默认 2s/req），
风控信号（403/429）由底座升级为 :class:`HeyboxBlocked` 中止本轮。

架构约定（架构检查卡片 01）：继承 :class:`BaseHttpClient` **必须挂**
``error_cls`` / ``blocked_cls`` —— 否则调用方的 ``except HeyboxError`` 静默失效。
"""

from __future__ import annotations

import hashlib
import re
import secrets
import string
import time
from typing import Callable

from . import classify
from .httpclient import BaseHttpClient, Blocked, HttpError

BASE = "https://api.xiaoheihe.cn"
#: 批量游戏基础信息端点（相对 :data:`BASE`；旧 `/game/web/get_game_detail/` 已 404）
PATH_INFOS = "/game/get_game_infos/"
#: 单批 appid 数（安全上限见 docs/data-sources.md「小黑盒」；回填脚本共用此常量）
BATCH_SIZE = 500

#: 浏览器形 UA（真实网页端形态；底座默认 UA 未在小黑盒验证过）
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) SteamDailyLowest-backfill/1.0"
)
#: 请求头 Referer（网页端形态；服务端不强制但带上更稳）
REFERER = "https://www.xiaoheihe.cn/"

#: 网页端公共参数（签名请求需带齐；版本号来自实测可用的公开 web 形态）
WEB_BASE_PARAMS = {
    "app": "heybox",
    "os_type": "web",
    "x_app": "heybox_website",
    "x_client_type": "web",
    "x_os_type": "Windows",
    "x_client_version": "",
    "client_type": "web",
    "web_version": "3.0",
    "version": "999.0.4",
}

#: hkey 签名映射表（从官方 web bundle 提取；样本见 tests/test_heybox.py）
SIGN_KEY = "AB45STUVWZEFGJ6CH01D237IXYPQRKLMN89"
_HEX = string.hexdigits.upper()[:16]

#: CJK 汉字判定用唯一出处 :data:`classify.CJK_RE`（与 ``report.clean_title_zh``
#: 同源）；假名排除是本客户端特有的质量闸，留在本地。
#: 日文假名（ひらがな \u3040-309f、カタカナ \u30a0-30ff、カタカナ補助 \u31f0-31ff、
#: 半角カタカナ \uff66-\uff9f）—— 真中文名永远不含假名。
_KANA_RE_CHARS = "\\u3040-\\u30ff\\u31f0-\\u31ff\\uff66-\\uff9f"

_CJK_RE = classify.CJK_RE
_KANA_RE = re.compile("[" + _KANA_RE_CHARS + "]")


class HeyboxError(HttpError):
    """小黑盒请求失败（不可重试或重试耗尽）。"""


class HeyboxBlocked(Blocked, HeyboxError):
    """连续 403 —— 滥用封禁，中止本轮并告警。"""


# ----------------------------------------------------------------------
# web 端请求签名（hkey）
# ----------------------------------------------------------------------
# 算法来源：官方 web bundle 的请求签名函数（KEY 硬编码在其中）。结构：
#   hkey = qm(md5(交织([qm(时间戳), wm(路径), wm(nonce)])[:20])[:5]) + 2 位校验位
# 真实抓包样本锁定在 tests/test_heybox.py::HkeyTest，改这里必须让样本继续通过。
def _s3(e: int) -> int:
    return ((e << 1) ^ 0x1B) & 0xFF if e & 0x80 else (e << 1) & 0xFF


def _pc(e: int) -> int:
    return _s3(e) ^ e


def _sf(e: int) -> int:
    return _pc(_s3(e))


def _bh(e: int) -> int:
    return _sf(_pc(_s3(e)))


def _lg(e: int) -> int:
    return _bh(e) ^ _sf(e) ^ _pc(e)


def _qwe(codes: list[int]) -> list[int]:
    """4x4 MDS 混合（原实现原地改写前 4 个元素，校验位依赖该副作用）。"""
    t = [0, 0, 0, 0]
    t[0] = _lg(codes[0]) ^ _bh(codes[1]) ^ _sf(codes[2]) ^ _pc(codes[3])
    t[1] = _pc(codes[0]) ^ _lg(codes[1]) ^ _bh(codes[2]) ^ _sf(codes[3])
    t[2] = _sf(codes[0]) ^ _pc(codes[1]) ^ _lg(codes[2]) ^ _bh(codes[3])
    t[3] = _bh(codes[0]) ^ _sf(codes[1]) ^ _pc(codes[2]) ^ _lg(codes[3])
    codes[:4] = t
    return codes


def _qm(text: str, table: str = SIGN_KEY, length: int = 0) -> str:
    pool = table[:length] if length != 0 else table
    return "".join(pool[ord(ch) % len(pool)] for ch in text)


def _wm(text: str, table: str = SIGN_KEY) -> str:
    return "".join(table[ord(ch) % len(table)] for ch in text)


def _wwe(parts: list[str]) -> str:
    return "".join(p[i] for i in range(max(len(p) for p in parts)) for p in parts if i < len(p))


def normalize_path(url_path: str) -> str:
    """规范化路径：去查询串、去空段、首尾补 ``/``。"""
    path = url_path.split("?", 1)[0]
    return "/" + "/".join(seg for seg in path.split("/") if seg) + "/"


def gen_nonce(length: int = 32) -> str:
    """生成 ``length`` 位大写十六进制 nonce（默认 32 位，与官方前端一致）。"""
    return "".join(secrets.choice(_HEX) for _ in range(length))


def hkey(url_path: str, timestamp: int, nonce: str) -> str:
    """计算 ``hkey`` 签名字段（算法见本模块头注释）。"""
    path = normalize_path(url_path)
    o = _qm(str(timestamp), SIGN_KEY, -2)
    a = _wm(path)
    s = _wm(nonce)
    seed = _wwe([o, a, s])[:20]
    digest = hashlib.md5(seed.encode("utf-8")).hexdigest()
    codes = [ord(c) for c in digest[-6:]]
    check = str(sum(_qwe(codes)) % 100).rjust(2, "0")
    return _qm(digest[:5], SIGN_KEY, -4) + check


def signed_params(url_path: str, timestamp: int | None = None,
                  nonce: str | None = None) -> dict:
    """返回可直接并入 query 的签名字段（``_time`` / ``nonce`` / ``hkey``）。"""
    if timestamp is None:
        timestamp = int(time.time())
    if nonce is None:
        nonce = gen_nonce()
    return {"_time": timestamp, "nonce": nonce, "hkey": hkey(url_path, timestamp, nonce)}


def has_cjk(text: str | None) -> bool:
    """文本是否含至少一个 CJK 汉字（茧 / 文明6 / 隻狼 都算）。"""
    return bool(_CJK_RE.search(text or ""))


def is_cn_name(name: str | None) -> bool:
    """返回名是否为**有效中文名**（回填入库的唯一质量闸，2026-10-09 定案）。

    - **含 ≥1 个 CJK 汉字**：单字中文名合法（用户举例《茧》COCOON），
      不能沿用 ``report.clean_title_zh`` 剥英文后 ``>= 2`` 的口径 —— 那是
      「剥完还剩多少」的另一回事。
    - **不含假名**：小黑盒对无译名的日文游戏返回原名（如 ``魔女の旅``），
      含汉字但也有假名 —— 写进 ``title_zh`` 等于把日文原名冒充中文名，拒。
      纯汉字日文原名（如 ``東方Project``）会过闸 —— 无害：它本来就是
      原名，展示等同英文回落。
    - 繁体**原样接受**（2026-10-09 定案）：不翻译、不转换；heybox 编辑名
      以简体为主，繁体只出现在仅有官方繁中的游戏。
    """
    if not name or not name.strip():
        return False
    return bool(_CJK_RE.search(name)) and not _KANA_RE.search(name)


def parse_infos(payload) -> dict[int, str]:
    """把 ``get_game_infos`` 响应收敛成 ``{steam_appid: name}``（只收非空名）。

    响应形态（实测见 docs/data-sources.md「小黑盒」）::

        {"status": "ok", "msg": "", "result": {"base_infos": [
            {"steam_appid": 289070, "name": "文明6", ...}, ...]}}

    ``status != "ok"`` / 缺 ``result`` / ``base_infos`` 非 list → 空 dict；
    单条缺 ``steam_appid`` 或 ``name`` 为空 → 跳过该条（调用方按「落空」处理）。
    响应整体异常（status=failed / 缺 result / base_infos 非 list）由
    :meth:`HeyboxClient.fetch_names` 抛 :class:`HeyboxError`，**不**静默当「没数据」。
    """
    if not isinstance(payload, dict) or payload.get("status") != "ok":
        return {}
    result = payload.get("result")
    if not isinstance(result, dict):
        return {}
    base_infos = result.get("base_infos")
    if not isinstance(base_infos, list):
        return {}
    out: dict[int, str] = {}
    for item in base_infos:
        if not isinstance(item, dict):
            continue
        try:
            appid = int(item.get("steam_appid"))
        except (TypeError, ValueError):
            continue
        if appid <= 0:
            continue
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            out[appid] = name.strip()
    return out


class HeyboxClient(BaseHttpClient):
    """小黑盒 HTTP 客户端：限流 + 五种响应处理全部继承底座。

    **风控零容忍**（``abort_on_risk_control = True``）：403/429 第一次出现就抛
    :class:`HeyboxBlocked`，不退避不等待 —— 小黑盒无官方配额文档，等待重试
    只会白烧回填的墙钟预算、还会加深风控印象；调用方（回填脚本）捕获
    ``Blocked`` 后立即落盘退出。403×2 → Blocked 的底座默认策略对其他客户端
    （ITAD/Steam）保持不变。
    """

    BASE = BASE
    error_cls = HeyboxError
    blocked_cls = HeyboxBlocked
    abort_on_risk_control = True

    def __init__(self, limiter, timeout: float = 25, pause: float = 0.0,
                 session=None, max_attempts: int = 4,
                 sleep: Callable[[float], None] = time.sleep,
                 log: Callable[[str], None] = lambda msg: None,
                 user_agent: str = DEFAULT_USER_AGENT):
        super().__init__(
            limiter=limiter, timeout=timeout, pause=pause, session=session,
            max_attempts=max_attempts, sleep=sleep, log=log, user_agent=user_agent,
        )

    def _endpoint(self, path: str) -> str:
        return "heybox"

    # ------------------------------------------------------------------
    # 业务端点
    # ------------------------------------------------------------------
    def fetch_names(self, appids, *, batch_size: int = BATCH_SIZE) -> dict[int, str]:
        """批量按 appid 取小黑盒名（原始名，可能仍是英文；质量闸由调用方过）。

        ``GET /game/get_game_infos/?appids=<a,b,…>&…``：每个批次自动带
        ``WEB_BASE_PARAMS`` + 签名 ``_time`` / ``nonce`` / ``hkey``；免登录。
        返回 ``{appid: name}`` —— 响应里没有的 appid 不在字典中（落空/未收录）；
        有 appid 但响应 ``status != "ok"`` 时抛 :class:`HeyboxError`（参数/签名错
        必须响亮失败，不能当「全都没译名」记负缓存）。
        """
        ids = [int(a) for a in dict.fromkeys(appids) if a]
        if not ids:
            return {}
        size = max(1, int(batch_size))
        out: dict[int, str] = {}
        batches = (len(ids) + size - 1) // size
        for start in range(0, len(ids), size):
            chunk = ids[start:start + size]
            params = dict(WEB_BASE_PARAMS)
            params["appids"] = ",".join(str(a) for a in chunk)
            params.update(signed_params(PATH_INFOS))
            payload = self.request(
                "GET", PATH_INFOS, params=params, headers={"Referer": REFERER})
            if not isinstance(payload, dict) or payload.get("status") != "ok":
                if isinstance(payload, dict):
                    detail = f"status={payload.get('status')!r} msg={payload.get('msg')!r}"
                else:
                    detail = f"body={str(payload)[:120]!r}"
                raise HeyboxError(f"小黑盒 get_game_infos 响应异常：{detail}")
            result = payload.get("result")
            if not isinstance(result, dict) or not isinstance(result.get("base_infos"), list):
                raise HeyboxError(
                    f"小黑盒 get_game_infos 响应结构异常：result={str(result)[:120]!r}")
            out.update(parse_infos(payload))
        self._log(f"[heybox] get_game_infos 批量 {batches} 次，"
                  f"命中 {len(out)}/{len(ids)}")
        return out

    def fetch_name(self, appid: int) -> str | None:
        """单个 appid 的便利包装（回填主路径用 :meth:`fetch_names` 批量）。"""
        return self.fetch_names([appid]).get(int(appid))


__all__ = [
    "BASE",
    "BATCH_SIZE",
    "DEFAULT_USER_AGENT",
    "PATH_INFOS",
    "REFERER",
    "SIGN_KEY",
    "WEB_BASE_PARAMS",
    "HeyboxBlocked",
    "HeyboxClient",
    "HeyboxError",
    "gen_nonce",
    "has_cjk",
    "hkey",
    "is_cn_name",
    "normalize_path",
    "parse_infos",
    "signed_params",
]

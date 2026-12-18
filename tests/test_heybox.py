# -*- coding: utf-8 -*-
"""小黑盒客户端（``src/heybox.py``，2026-10-09；2026-12-18 改批量接口）单测。

不发任何网络请求（``session`` 注入假对象）。覆盖：

- :func:`is_cn_name` 质量闸：单字《茧》过 / 假名拒 / 繁体过 / 纯英文拒；
- :func:`hkey` 签名算法：用真实抓包样本锁定（算法漂移测试先红）；
- :func:`parse_infos` 批量响应收敛（status ok / error / 缺字段 / 空名）；
- :meth:`HeyboxClient.fetch_names` 批量请求形态（``get_game_infos`` + 签名字段）、
  分批/去重、status failed 响亮报错、403/429 → :class:`HeyboxBlocked` ——
  **架构红线**：``error_cls`` / ``blocked_cls`` 必须挂对，否则调用方
  ``except HeyboxError`` 静默失效（卡片 01 的教训）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.heybox import (  # noqa: E402
    BASE,
    PATH_INFOS,
    WEB_BASE_PARAMS,
    HeyboxBlocked,
    HeyboxClient,
    HeyboxError,
    gen_nonce,
    has_cjk,
    hkey,
    is_cn_name,
    parse_infos,
    signed_params,
)
from src.httpclient import Blocked, HttpError  # noqa: E402
from src.ratelimit import RateLimiter  # noqa: E402


def _limiter() -> RateLimiter:
    return RateLimiter(name="test", max_calls=1000, window_seconds=60.0,
                       min_interval=0.0, clock=lambda: 0.0, sleep=lambda s: None)


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else ("null" if payload is None else "x")
        self.headers = headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def request(self, method, url, params=None, json=None, timeout=None, **kw):
        self.calls.append({"method": method, "url": url, "params": params,
                           "headers": kw.get("headers")})
        return self.responses.pop(0)


def infos_payload(items):
    return {"status": "ok", "msg": "", "result": {"base_infos": items}}


class IsCnNameTest(unittest.TestCase):
    def test_single_char_cocoon_passes(self):
        # 用户举例：茧（COCOON）—— 中文名可以只有一个字
        self.assertTrue(is_cn_name("茧"))

    def test_normal_and_traditional_pass(self):
        self.assertTrue(is_cn_name("文明6"))
        self.assertTrue(is_cn_name("隻狼"))                 # 繁体原样接受
        self.assertTrue(is_cn_name("艾尔登法环"))

    def test_kana_rejected_even_with_hanzi(self):
        self.assertFalse(is_cn_name("魔女の旅"))            # 含汉字也有假名 → 拒
        self.assertFalse(is_cn_name("ここのつ"))            # 纯假名 → 拒
        self.assertFalse(is_cn_name("ｷﾞﾙﾄﾞ"))              # 半角片假名 → 拒

    def test_pure_hanzi_japanese_original_passes_harmlessly(self):
        # 纯汉字日文原名过闸 —— 无害：本来就是原名，展示等同英文回落
        self.assertTrue(is_cn_name("東方Project"))

    def test_english_and_empty_rejected(self):
        self.assertFalse(is_cn_name("Elden Ring"))
        self.assertFalse(is_cn_name(""))
        self.assertFalse(is_cn_name(None))
        self.assertFalse(is_cn_name("   "))

    def test_has_cjk(self):
        self.assertTrue(has_cjk("茧"))
        self.assertTrue(has_cjk("ab 明 cd"))
        self.assertFalse(has_cjk("Elden Ring"))
        self.assertFalse(has_cjk("ここのつ"))               # 假名不是汉字


class HkeyTest(unittest.TestCase):
    """签名算法锁定：样本来自官方 web bundle 真实抓包（与开源实现对照一致）。"""

    SAMPLES = [
        ("/bbs/app/feeds", 1793159576, "E228D657D7AE3182EFDA4283E2C32F06", "VS2S006"),
        ("/bbs/app/feeds/banner", 1793159576, "B358F4066EC902AACCE68BBCA66EDDE2", "D7PV763"),
        ("/account/restore_login", 1793159576, "22BF3B0F660816C5929439F2E9D80299", "YT0TV70"),
        ("/bbs/app/topic/categories", 1793159576, "D78865C774303864E97ECB6119BC30C4", "VUP1022"),
    ]

    def test_known_samples(self):
        for path, ts, nonce, expect in self.SAMPLES:
            with self.subTest(path=path):
                self.assertEqual(hkey(path, ts, nonce), expect)

    def test_path_with_or_without_trailing_slash_same_signature(self):
        self.assertEqual(hkey("/game/get_game_infos", 1793159576, "A" * 32),
                         hkey("/game/get_game_infos/", 1793159576, "A" * 32))
        self.assertEqual(hkey("/game/get_game_infos?appids=1", 1793159576, "A" * 32),
                         hkey("/game/get_game_infos/", 1793159576, "A" * 32))

    def test_signed_params_shape(self):
        params = signed_params("/game/get_game_infos/", timestamp=1793159576,
                               nonce="E228D657D7AE3182EFDA4283E2C32F06")
        self.assertEqual(params["_time"], 1793159576)
        self.assertEqual(params["nonce"], "E228D657D7AE3182EFDA4283E2C32F06")
        self.assertEqual(len(params["hkey"]), 7)
        self.assertEqual(params["hkey"],
                         hkey("/game/get_game_infos/", 1793159576,
                              "E228D657D7AE3182EFDA4283E2C32F06"))

    def test_gen_nonce(self):
        nonce = gen_nonce()
        self.assertEqual(len(nonce), 32)
        self.assertTrue(all(c in "0123456789ABCDEF" for c in nonce))


class ParseInfosTest(unittest.TestCase):
    def test_ok_shape_with_skipping(self):
        payload = infos_payload([
            {"steam_appid": 289070, "name": " 文明6 "},
            {"steam_appid": 1030300, "name": "空洞骑士：丝之歌"},
            {"steam_appid": 42, "name": "   "},                 # 空名跳过
            {"steam_appid": "bad", "name": "坏 appid"},         # 非法 id 跳过
            {"steam_appid": 0, "name": "零"},                   # <=0 跳过
            "junk",
        ])
        self.assertEqual(parse_infos(payload),
                         {289070: "文明6", 1030300: "空洞骑士：丝之歌"})

    def test_bad_shapes_return_empty(self):
        self.assertEqual(parse_infos({"status": "error", "msg": "fail"}), {})
        self.assertEqual(parse_infos({"status": "ok", "result": None}), {})
        self.assertEqual(parse_infos({"status": "ok", "result": {}}), {})
        self.assertEqual(parse_infos({"status": "ok", "result": {"base_infos": []}}), {})
        self.assertEqual(parse_infos({"status": "ok", "result": {"base_infos": "abc"}}), {})
        self.assertEqual(parse_infos({"status": "ok", "result": {"base_infos": {}}}), {})
        self.assertEqual(parse_infos(None), {})
        self.assertEqual(parse_infos("junk"), {})


class HeyboxClientTest(unittest.TestCase):
    def _client(self, responses):
        return HeyboxClient(limiter=_limiter(), session=FakeSession(responses))

    def test_error_cls_hooks_are_wired(self):
        # 架构红线（卡片 01）：传输出口只抛宿主异常类
        self.assertTrue(issubclass(HeyboxError, HttpError))
        self.assertTrue(issubclass(HeyboxBlocked, Blocked))
        self.assertTrue(issubclass(HeyboxBlocked, HeyboxError))
        self.assertIs(HeyboxClient.error_cls, HeyboxError)
        self.assertIs(HeyboxClient.blocked_cls, HeyboxBlocked)

    def test_fetch_names_hits_batch_endpoint_with_signature(self):
        session = FakeSession([FakeResponse(payload=infos_payload([
            {"steam_appid": 289070, "name": "文明6"},
            {"steam_appid": 1030300, "name": "空洞骑士：丝之歌"},
        ]))])
        client = self._client([])
        client.session = session
        self.assertEqual(client.fetch_names([289070, 1030300]),
                         {289070: "文明6", 1030300: "空洞骑士：丝之歌"})
        call = session.calls[0]
        self.assertTrue(call["url"].startswith(BASE + PATH_INFOS))
        params = call["params"]
        self.assertEqual(params["appids"], "289070,1030300")
        # 批量接口需要 web 公共参数 + 签名字段（不再是无 hkey 的旧单条接口）
        for key, val in WEB_BASE_PARAMS.items():
            self.assertEqual(params[key], val)
        self.assertEqual(call["headers"], {"Referer": "https://www.xiaoheihe.cn/"})
        self.assertEqual(params["hkey"], hkey(PATH_INFOS, params["_time"], params["nonce"]))

    def test_fetch_names_chunks_dedupes_and_handles_missing(self):
        session = FakeSession([
            FakeResponse(payload=infos_payload([{"steam_appid": 111, "name": "甲"}])),
            FakeResponse(payload=infos_payload([{"steam_appid": 333, "name": "丙"}])),
        ])
        client = self._client([])
        client.session = session
        self.assertEqual(client.fetch_names([111, 222, 111, 333], batch_size=2),
                         {111: "甲", 333: "丙"})
        self.assertEqual([c["params"]["appids"] for c in session.calls],
                         ["111,222", "333"])

    def test_fetch_names_empty_input_no_request(self):
        session = FakeSession([])
        client = self._client([])
        client.session = session
        self.assertEqual(client.fetch_names([]), {})
        self.assertEqual(session.calls, [])

    def test_fetch_names_status_failed_raises_not_silent_miss(self):
        client = self._client([FakeResponse(payload={
            "status": "failed", "msg": "缺少必要参数[nonce]"})])
        with self.assertRaises(HeyboxError):
            client.fetch_names([289070])

    def test_fetch_names_malformed_result_raises_not_silent_miss(self):
        """status=ok 但缺 result / base_infos 非 list → 响应异常必须报错，
        不能静默返回空 dict 让回填把所有 appid 记成 90 天负缓存。"""
        bad_payloads = [
            {"status": "ok", "result": None},
            {"status": "ok", "result": {}},
            {"status": "ok", "result": {"base_infos": None}},
            {"status": "ok", "result": {"base_infos": "oops"}},
            {"status": "ok", "result": {"base_infos": 123}},
        ]
        for payload in bad_payloads:
            with self.subTest(payload=payload):
                client = self._client([FakeResponse(payload=payload)])
                with self.assertRaises(HeyboxError):
                    client.fetch_names([289070])

    def test_fetch_name_single_wrapper(self):
        client = self._client([FakeResponse(payload=infos_payload([
            {"steam_appid": 289070, "name": "文明6"}]))])
        self.assertEqual(client.fetch_name(289070), "文明6")

    def test_single_403_raises_blocked_immediately(self):
        # 风控零容忍（abort_on_risk_control=True）：403 第一次就抛 Blocked，
        # 不等 5 分钟、不等第二次 —— 底座默认策略（403×2）只对其他客户端生效
        client = self._client([FakeResponse(status_code=403)])
        with self.assertRaises(HeyboxBlocked):
            client.fetch_names([289070])

    def test_single_429_raises_blocked_immediately(self):
        client = self._client([FakeResponse(status_code=429)])
        with self.assertRaises(HeyboxBlocked):
            client.fetch_names([289070])

    def test_exhausted_retries_raise_host_error(self):
        client = self._client([FakeResponse(status_code=500)] * 4)
        with self.assertRaises(HeyboxError):
            client.fetch_names([289070])


if __name__ == "__main__":
    unittest.main()

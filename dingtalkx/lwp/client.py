"""LWP 长链客户端 — lws 握手 + 加密收发循环.

链路结构:
1. hello 请求: [0x10][len][0x87 0x80] + TLV(01=ver,02=sni,03=客户端公钥,04/05=双nonce种子,82=vhost,84=ua)
2. 会话 KEY = X25519(客户端临时私钥, 服务器 pin 静态公钥) — 无 KDF
3. 数据记录: [0x30][len][0x80 0x00] + ChaCha20-Poly1305(ct+tag, 8B nonce, AAD=空)
4. nonce: 双计数器 (rx/tx 独立, 种子=hello TLV 04/05), 每条记录 +1 (大端 u64)
5. LWP 帧: 类HTTP文本 "LWP /r/xxx\\nmid:<hex> \\n<hdr>:<v>\\n...\\n\\n" + msgpack body
"""
from __future__ import annotations

import asyncio
import logging
import os
import socket
import struct
from dataclasses import dataclass, field
from typing import Callable, Optional

from .. import consts
from . import crypto
from .frame import LwpFrame, build_hello, parse_frame, parse_hello_resp
from .wire import encode_frame, headers_for, profile_for, resolve_client_profile, resolve_edition

log = logging.getLogger("dingtalkx.lwp")

# 服务器 pin 静态公钥 (lws URL pub-key 参数)
PIN_SERVER_PUB = bytes.fromhex(
    "118675f66fa3df0dbdd4418b2a2711d95593873e7f037e17515cfe64f660b512"
)

# 直连 IP 池 (中國杭州節點, 僅在 region=cn 或指定 direct_ip 時使用)
LWS_DIRECT_IPS = ["59.82.29.130"]


def resolve_lws_endpoint(
    host: Optional[str] = None,
    direct_ip: Optional[str] = None,
    region: Optional[str] = None,
    edition: Optional[str] = None,
) -> tuple[str, str, Optional[str]]:
    """依版本、參數與環境變數決定 LWS 連線節點 (region, host, direct_ip).

    優先順序:
      1. 顯式傳入參數 host / direct_ip / region
      2. 環境變數 DINGTALKX_LWS_REGION (auto/dns/sg/us/cn)
      3. 版本預設區域（cn -> cn 杭州直連；global -> sg 新加坡國際節點）
      4. 環境變數 DINGTALKX_LWS_HOST / DINGTALKX_LWS_DIRECT_IP 覆寫
    """
    ed = resolve_edition(edition)
    preset_region = consts.EDITIONS[ed]["region"]
    reg = (region or os.environ.get("DINGTALKX_LWS_REGION") or preset_region).strip().lower()
    if reg not in consts.LWS_REGIONS:
        log.warning("未知的 DINGTALKX_LWS_REGION=%r，回退為 %s（可用: %s）",
                    reg, preset_region, ",".join(consts.LWS_REGIONS.keys()))
        reg = preset_region
    default_host, default_ip = consts.LWS_REGIONS[reg]

    env_host = (os.environ.get("DINGTALKX_LWS_HOST") or "").strip()
    final_host = host or env_host or default_host

    if direct_ip is not None:
        final_ip: Optional[str] = direct_ip.strip() or None
    elif "DINGTALKX_LWS_DIRECT_IP" in os.environ:
        env_ip = os.environ["DINGTALKX_LWS_DIRECT_IP"].strip()
        final_ip = None if env_ip.lower() in ("", "none", "auto", "dns") else env_ip
    else:
        final_ip = default_ip or None

    return reg, final_host, final_ip


def parse_hello_tlv(pt: bytes) -> dict[int, bytes]:
    """hello resp 明文 TLV: [tag(1B)][len(2B BE)][value]..."""
    out: dict[int, bytes] = {}
    i = 0
    while i + 3 <= len(pt):
        tag = pt[i]
        ln = int.from_bytes(pt[i + 1:i + 3], 'big')
        if i + 3 + ln > len(pt):
            break
        out[tag] = pt[i + 3:i + 3 + ln]
        i += 3 + ln
    return out


@dataclass
class RpcRequest:
    uri: str
    body: bytes = b""
    headers: dict = field(default_factory=dict)
    mid: int = 0


@dataclass
class RpcResponse:
    uri: str
    mid: int = 0
    status: int = 0
    headers: dict = field(default_factory=dict)
    body: bytes = b""


PushHandler = Callable[[str, bytes], None]


class LwpClient:
    """单条 lws 长链上的 LWP 会话."""

    def __init__(self, host: Optional[str] = None, port: int = consts.LWS_PORT,
                 direct_ip: Optional[str] = None, region: Optional[str] = None,
                 edition: Optional[str] = None):
        self.edition = resolve_edition(edition)
        self.region, self.host, self.direct_ip = resolve_lws_endpoint(
            host=host, direct_ip=direct_ip, region=region, edition=self.edition,
        )
        self.port = port
        self.dc: str = ""
        self.peer: str = ""
        self._mid = 0x00510000
        self._pending: dict[int, asyncio.Future] = {}
        self._write_lock = asyncio.Lock()
        self._push_handlers: dict[str, list[PushHandler]] = {}
        self._event_waiters: list = []
        self.on_any_push = None   # debug: (topic, body) 回调, 优先于分发
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self.session_id: str = ""
        self.device_id: str = consts.DID
        self.token: str = ""
        self.corp_id: str = consts.CORP_ID
        self.fc_ver: str = consts.FC_VER
        self.set_ver: str = consts.SET_VER
        self.sync_header: str = consts.SYNC_HEADER
        self.via: str = consts.VIA
        # login: 冷心跳 407 + reg/init 414; session: 业务头只留 dt/len, 心跳 23
        self.header_mode: str = "login"
        # 加密状态
        self._priv = None
        self._key: Optional[bytes] = None
        self._tx_ctr = 0          # 发送计数器 (hello TLV 04 种子)
        self._rx_ctr = 0          # 接收计数器 (hello TLV 05 种子)
        self._rx_seed = b""
        self._tx_seed = b""
        self._hello_resp_raw: bytes = b""
        self._reader_task: Optional[asyncio.Task] = None

    # ---------- mid ----------
    def next_mid(self) -> int:
        # 随机起点 + 递增: 避免与旧会话 mid 碰撞触发服务器幂等重放 (旧密文解不开 -> CryptoError)
        if self._mid == 0x00510000 and not getattr(self, "_mid_seeded", False):
            import random as _r
            self._mid = _r.randint(0x100000, 0x7FFFF00)
            self._mid_seeded = True
        self._mid += 1
        return self._mid

    # ---------- 连接 / lws 握手 ----------
    async def connect(self):
        from cryptography.hazmat.primitives.asymmetric.x25519 import (
            X25519PrivateKey, X25519PublicKey,
        )
        target = self.direct_ip or self.host
        log.info("LWP 開始連線 edition=%s region=%s target=%s:%s host=%s direct_ip=%s did=%s",
                 self.edition, self.region, target, self.port, self.host, self.direct_ip or "(DNS)", self.device_id[:8])
        # 指定 AF_INET (IPv4) 避免部分雙棧網路優先解析到中國 IPv6 節點
        self._reader, self._writer = await asyncio.open_connection(
            target, self.port, family=socket.AF_INET,
        )
        peer_info = self._writer.get_extra_info("peername")
        self.peer = f"{peer_info[0]}:{peer_info[1]}" if isinstance(peer_info, tuple) and len(peer_info) >= 2 else str(peer_info or target)

        # 1) 生成客户端临时 X25519 密钥对 + 双 nonce 种子
        self._priv = X25519PrivateKey.generate()
        client_pub = self._priv.public_key().public_bytes_raw()
        self._tx_seed = os.urandom(8)
        self._rx_seed = os.urandom(8)
        self._tx_ctr = int.from_bytes(self._tx_seed, "big")
        self._rx_ctr = int.from_bytes(self._rx_seed, "big")

        # 2) 发 hello ([0x10][len][0x87 0x80] + TLV)
        # TLV: 01=ver 02=sni 03=客户端公钥 04=tx种子(本端加密用) 05=rx种子(对端加密用) 82=vhost 84=ua
        hello = build_hello(client_pub, self._tx_seed, self._rx_seed,
                            sni=consts.LWS_SNI, vhost=consts.VHOST,
                            ua="win/4.3.14-dingtalk.atlas4-SNAPSHOT")  # 与客户端一致
        self._writer.write(hello)
        await self._writer.drain()

        # 3) 会话 KEY = 原始 X25519(私钥, pin 静态服务器公钥) — 无 KDF
        self._key = self._priv.exchange(X25519PublicKey.from_public_bytes(PIN_SERVER_PUB))

        # 4) 收 hello resp: [0x00][len][0x85 0x00] + AEAD(nonce=TLV05种子+1 大端) + 明文TLV
        hdr = await self._reader.readexactly(4)
        assert hdr[0] == 0x00, f"hello resp type=0x{hdr[0]:02x}"
        payload = await self._reader.readexactly(hdr[1])
        nonce = self._next_rx_nonce()           # hello resp = RX 记录 #1 (种子+1)
        pt = crypto.aead_decrypt(self._key, nonce, payload)
        fields = parse_hello_tlv(pt)
        code = int.from_bytes(fields.get(0x82, b"\x00\x00"), "big")
        if code != 200:
            log.error("LWP hello 握手被拒 peer=%s code=%s fields=%s",
                      self.peer, code, {hex(k): v[:20].hex() for k, v in fields.items()})
            raise ConnectionError(f"hello rejected code={code} fields={ {k: v[:20] for k, v in fields.items()} }")
        self.session_id = fields.get(0x83, b"").decode(errors="replace")  # k0_...
        self.dc = fields.get(0x80, b"").decode(errors="replace")
        log.info("LWP hello 握手成功 edition=%s region=%s peer=%s dc=%r code=%s sid=%s tlv_tags=%s",
                 self.edition, self.region, self.peer, self.dc, code, self.session_id[:24], [hex(k) for k in fields.keys()])

        # 5) 启动读循环 (响应/推送分发)
        self._reader_task = asyncio.create_task(self._read_loop())
        return dict(code=code, dc=self.dc, peer=self.peer, region=self.region, edition=self.edition,
                    key=self._key.hex(),
                    tx_seed=self._tx_seed.hex(), rx_seed=self._rx_seed.hex(),
                    session_id=self.session_id,
                    hello_fields={k: v.hex() for k, v in fields.items()})

    async def close(self):
        log.info("LWP 關閉連線 did=%s pending=%d", self.device_id[:8], len(self._pending))
        if self._reader_task:
            self._reader_task.cancel()
            self._reader_task = None
        if self._writer:
            self._writer.close()
            await self._writer.wait_closed()

    # ---------- 记录层 (加密) ----------
    # nonce 映射: TX = TLV04种子+n, RX = TLV05种子+n, 独立计数
    def _next_tx_nonce(self) -> bytes:
        self._tx_ctr += 1
        return struct.pack(">Q", self._tx_ctr)

    def _next_rx_nonce(self) -> bytes:
        self._rx_ctr += 1
        return struct.pack(">Q", self._rx_ctr)

    def send_record(self, plaintext: bytes, rec_type: int = 0x30):
        wire = crypto.build_record(rec_type, plaintext, self._key, self._next_tx_nonce())
        self._writer.write(wire)

    async def recv_record(self) -> tuple[int, bytes]:
        try:
            hdr = await self._reader.readexactly(4)
        except Exception as e:
            log.warning("recv_record 讀取 4B 標頭失敗: %s: %s (rx_ctr=%d tx_ctr=%d)",
                        type(e).__name__, e, self._rx_ctr, self._tx_ctr)
            raise
        # 记录长度 = 12 位: ((type & 0x0F) << 8) | len8
        # type 高 4 位 0x3 = 数据记录族 (0x30..0x3F), 全部 AEAD 加密且消耗 nonce
        rec_type = hdr[0] & 0xF0
        plen = ((hdr[0] & 0x0F) << 8) | hdr[1]
        if hdr[0] & 0x08:
            log.warning("recv_record 標頭 bit3=1 (超過 11 位長度): hdr=%s rec_type=0x%02x plen=%d",
                        hdr.hex(), rec_type, plen)
        try:
            payload = await self._reader.readexactly(plen)
        except Exception as e:
            log.warning("recv_record 讀取 payload(%dB) 失敗 hdr=%s: %s: %s",
                        plen, hdr.hex(), type(e).__name__, e)
            raise
        nonce = self._next_rx_nonce()
        try:
            pt = crypto.aead_decrypt(self._key, nonce, payload)
            log.debug("recv_record 成功 hdr=%s rec_type=0x%02x plen=%d pt_len=%d",
                      hdr.hex(), rec_type, plen, len(pt))
            return rec_type, pt
        except Exception as dec_err:
            # 计数失步自愈: 大范围锚定
            base = self._rx_ctr
            log.warning("recv_record AEAD 解密失敗 (%s: %s) hdr=%s plen=%d rx_ctr=%d，嘗試重錨",
                        type(dec_err).__name__, dec_err, hdr.hex(), plen, base)
            for delta in (-2, -1, 1, 2, 3, 4, 5, -3, -4, 8, 16, 32, 64, 128, 256, -8, -16, -32, -64, -128, -256):
                try:
                    cand = struct.pack(">Q", (base + delta) % (1 << 64))
                    pt = crypto.aead_decrypt(self._key, cand, payload)
                    self._rx_ctr = int.from_bytes(cand, "big")
                    log.warning("[heal] rx 計數重錨成功: %d -> %d (delta %d) pt_len=%d",
                                base, self._rx_ctr, delta, len(pt))
                    print(f"[heal] rx 计数重锚: {base} -> {self._rx_ctr} (delta {delta})", flush=True)
                    return rec_type, pt
                except Exception:
                    continue
            log.error("recv_record AEAD 解密重錨全部失敗 hdr=%s plen=%d rx_ctr=%d",
                      hdr.hex(), plen, base)
            raise

    # ---------- LWP 帧 ----------
    def default_headers(self) -> dict:
        """兼容旧调用. 真正发出去的头由 headers_for 按固定顺序重排, 并强制带 did."""
        prof = resolve_client_profile(self)
        out = {
            "app-key": prof["app-key"],
            "cache-header": consts.CACHE_LOGIN,
            "cs-idx-ver": "0",
            "did": self.device_id,
            "dt": "p",
            "tz": prof["tz"],
            "ua": prof["ua"],
            "vhost": consts.VHOST,
            "wv": consts.WV,
        }
        if prof["client-glo-unit"]:
            out["client-glo-unit"] = prof["client-glo-unit"]
        return out

    def build_headers(self, uri: str, body: bytes, profile: str | None = None) -> list[tuple[str, str]]:
        prof = profile or profile_for(uri, self.header_mode)
        rows = headers_for(prof, self, body)
        if prof in ("login", "hb_cold", "reg_init_short", "reg_init_full", "reg_small", "reg_corp", "reg_sub"):
            if not any(k == "did" for k, _ in rows) or len(self.device_id) != 32:
                raise ValueError("did missing or length != 32")
        if body and prof not in ("hb_cold", "hb_bare", "reg_init_short", "reg_init_full"):
            len_vals = [v for k, v in rows if k == "len"]
            if len_vals != [str(len(body))]:
                raise ValueError(f"len header {len_vals} != body {len(body)}")
        return rows

    def _encode_lwp(self, uri: str, mid: int, headers, body: bytes) -> bytes:
        if isinstance(headers, dict):
            rows = list(headers.items())
        else:
            rows = list(headers)
        return encode_frame(uri, mid, rows, body)

    async def request(self, uri: str, body: bytes = b"",
                      headers=None, timeout: float = 15.0,
                      profile: str | None = None) -> RpcResponse:
        mid = self.next_mid()
        if headers is None:
            rows = self.build_headers(uri, body, profile)
        elif isinstance(headers, dict):
            # 调用方只许覆盖值, 头集合和顺序仍走固定 profile, 避免漏 did
            rows = self.build_headers(uri, body, profile)
            overlay = dict(headers)
            overlay.pop("len", None)
            rows = [(k, overlay.get(k, v)) for k, v in rows]
            if body:
                rows = [(k, str(len(body)) if k == "len" else v) for k, v in rows]
        else:
            rows = list(headers)
        fut = asyncio.get_running_loop().create_future()
        wire_frame = self._encode_lwp(uri, mid, rows, body)
        is_hb = (uri == consts.HEARTBEAT_URI)
        if is_hb:
            log.debug(
                "LWP 發送請求 uri=%s mid=%08x profile=%s mode=%s body_len=%d frame_len=%d",
                uri, mid, profile or profile_for(uri, self.header_mode),
                self.header_mode, len(body), len(wire_frame),
            )
        else:
            hdr_preview = {
                k: ("<redacted>" if k == "token" else v)
                for k, v in rows
                if k in ("app-key", "cache-header", "client-glo-unit", "dt-global-edition", "tz", "ua")
            }
            log.info(
                "LWP 發送請求 uri=%s mid=%08x profile=%s mode=%s body_len=%d frame_len=%d key_headers=%s",
                uri, mid, profile or profile_for(uri, self.header_mode),
                self.header_mode, len(body), len(wire_frame), hdr_preview,
            )
        async with self._write_lock:
            self._pending[mid] = fut
            self.send_record(wire_frame)
            await self._writer.drain()
        try:
            resp = await asyncio.wait_for(fut, timeout)
            (log.debug if is_hb else log.info)(
                "LWP 收到回應 uri=%s mid=%08x status=%s body_len=%d headers=%s",
                uri, mid, resp.status, len(resp.body), resp.headers,
            )
            return resp
        except Exception as e:
            reader_done = self._reader_task.done() if self._reader_task else True
            reader_err = None
            if reader_done and self._reader_task and not self._reader_task.cancelled():
                try:
                    reader_err = self._reader_task.exception()
                except Exception:
                    pass
            log.warning(
                "LWP 請求失敗 uri=%s mid=%08x timeout=%s err=%s: %s reader_done=%s reader_err=%r",
                uri, mid, timeout, type(e).__name__, e, reader_done, reader_err,
            )
            raise
        finally:
            self._pending.pop(mid, None)

    # ---------- 推送 ----------
    async def _ack_server_push(self, frame):
        """推送 ack 按连接阶段分两种:
        - 登录页 (header_mode=login): 全头 ack = '200\\nmid:<原mid> 0\\n' + hb_cold 8 头
          (QR 阶段每条 /s/syncDev 后必回)
        - 登录后会话 (header_mode=session): 20B 裸 ack '200\\nmid:<原mid> 0\\n\\n' 无任何附加头
        不 ack 会被服务器掐."""
        if not frame.mid:
            log.warning("LWP 推送缺少 mid，無法回覆 ACK uri=%s headers=%s",
                        frame.uri, frame.headers)
            return
        if self.header_mode == "login":
            rows = headers_for("hb_cold", self, b"")
            # frame.mid 可能已自帶 " 0"（如 "4b6a0001 0"），避免重複拼接成 "mid:xxx 0 0"
            mid_val = frame.mid if " " in frame.mid else f"{frame.mid} 0"
            mid_line = f"mid:{mid_val}"
            lines = ["200", mid_line] + [f"{k}:{v}" for k, v in rows]
            payload = ("\n".join(lines) + "\n\n").encode()
        else:
            mid_line = "mid:" + frame.mid
            payload = ("200\n" + mid_line + "\n\n").encode()
        log.info("LWP 回覆推送 ACK uri=%s mode=%s raw_mid=%r ack_mid_line=%r payload_len=%d",
                 frame.uri, self.header_mode, frame.mid, mid_line, len(payload))
        async with self._write_lock:
            self.send_record(payload)
            await self._writer.drain()

    def on_push(self, topic: str, handler: PushHandler):
        self._push_handlers.setdefault(topic, []).append(handler)

    async def wait_push_event(self, matcher, timeout: float = 300.0):
        """等一条满足 matcher(topic, body)->bool 的推送, 返回 (topic, body)."""
        fut = asyncio.get_running_loop().create_future()
        entry = (matcher, fut)
        self._event_waiters.append(entry)
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            if entry in self._event_waiters:
                self._event_waiters.remove(entry)

    async def subscribe(self, topic: str):
        """LWP 推送随登录会话自动生效, 无显式订阅帧 — 占位."""
        return None

    async def heartbeat_loop(self, interval: float = 42.0):
        """42s 周期心跳 (与客户端一致)."""
        while True:
            try:
                r = await self.request(consts.HEARTBEAT_URI, timeout=10)
                log.debug("LWP 心跳回應 status=%s", r.status)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("LWP 心跳失敗: %s: %s", type(e).__name__, e)
            await asyncio.sleep(interval)

    def _collect_fragment(self, plaintext: bytes) -> bytes | None:
        """大包分片: 12 字节头 + 载荷. 头里的 u32 是拼接后的总长."""
        if plaintext.startswith(b"\x00\x00\x02\x00") and len(plaintext) >= 12:
            total = int.from_bytes(plaintext[8:12], "big")
            prev = len(getattr(self, "_frag_buf", b""))
            self._frag_buf = getattr(self, "_frag_buf", b"") + plaintext[12:]
            self._frag_need = total
            log.info("LWP 收到分片頭=%s payload=%dB 累計=%d/%dB (原本=%dB)",
                     plaintext[:12].hex(), len(plaintext) - 12,
                     len(self._frag_buf), total, prev)
            if len(self._frag_buf) < total:
                return None
            frame, self._frag_buf = self._frag_buf[:total], self._frag_buf[total:]
            log.info("LWP 分片重組完成 frame_len=%dB 剩餘緩衝=%dB",
                     len(frame), len(self._frag_buf))
            return frame
        if getattr(self, "_frag_buf", b""):
            log.warning("LWP 分片緩衝尚未完成 (累計=%d/%dB)，卻收到非 00000200 封包 len=%d head=%s",
                        len(self._frag_buf), getattr(self, "_frag_need", 0),
                        len(plaintext), plaintext[:24].hex())
        elif plaintext and plaintext[:1] not in (b"L", b"/", b"1", b"2", b"3", b"4", b"5"):
            log.warning("LWP 收到非標準開頭明文封包 len=%d head_hex=%s head_repr=%r",
                        len(plaintext), plaintext[:24].hex(), plaintext[:40])
        return plaintext

    # ---------- 读循环 ----------
    async def _read_loop(self):
        log.debug("LWP _read_loop 啟動 did=%s", self.device_id[:8])
        try:
            while True:
                rec_type, plaintext = await self.recv_record()
                dump = getattr(self, "debug_dir", None)
                if dump:
                    try:
                        import os
                        os.makedirs(dump, exist_ok=True)
                        n = getattr(self, "_dbg_n", 0) + 1
                        self._dbg_n = n
                        open(os.path.join(dump, f"rx_{n:04d}_{len(plaintext)}.bin"), "wb").write(plaintext)
                    except Exception:
                        pass
                if rec_type != 0x30:
                    log.warning("LWP 忽略非 0x30 記錄 rec_type=0x%02x len=%d head=%s",
                                rec_type, len(plaintext), plaintext[:32].hex())
                    continue
                joined = self._collect_fragment(plaintext)
                if joined is None:
                    continue
                frame = parse_frame(joined)
                raw_body_len = len(frame.body)
                if frame.headers.get("zip") == "true" and frame.body[:2] == b"\x1f\x8b":
                    import zlib
                    try:
                        frame.body = zlib.decompressobj(31).decompress(frame.body)
                        log.debug("LWP gzip 解壓完成 %dB -> %dB", raw_body_len, len(frame.body))
                    except Exception as e:
                        log.exception("LWP gzip 解壓失敗 raw_len=%d head=%s",
                                      raw_body_len, frame.body[:16].hex())
                        raise
                try:
                    mid = int(frame.mid.split()[0], 16) if frame.mid else 0
                except ValueError:
                    log.error("LWP 解析 mid 失敗 startline=%r raw_mid=%r headers=%s",
                              frame.startline, frame.mid, frame.headers)
                    mid = 0
                fut = self._pending.pop(mid, None)
                if fut and not fut.done():
                    fut.set_result(RpcResponse(
                        uri=frame.uri, mid=mid, status=frame.status,
                        headers=frame.headers, body=frame.body,
                    ))
                elif frame.uri.startswith("/s/"):
                    log.info("LWP 收到伺服器推送 uri=%s raw_mid=%r headers=%s body_len=%d",
                             frame.uri, frame.mid, frame.headers, len(frame.body))
                    await self._ack_server_push(frame)
                    if self.on_any_push:
                        try:
                            self.on_any_push(frame.uri, frame.body)
                        except Exception:
                            log.exception("LWP on_any_push 回調異常 uri=%s", frame.uri)
                    for h in self._push_handlers.get(frame.uri, []):
                        try:
                            h(frame.uri, frame.body)
                        except Exception:
                            log.exception("LWP push handler 異常 uri=%s", frame.uri)
                    still = []
                    for matcher, wfut in self._event_waiters:
                        try:
                            matched = matcher(frame.uri, frame.body)
                        except Exception:
                            log.exception("LWP event waiter matcher 異常 uri=%s", frame.uri)
                            matched = False
                        if matched and not wfut.done():
                            wfut.set_result((frame.uri, frame.body))
                        else:
                            still.append((matcher, wfut))
                    self._event_waiters = still
                else:
                    log.warning(
                        "LWP 收到未匹配幀 (丟棄) startline=%r uri=%r status=%s raw_mid=%r "
                        "parsed_mid=%08x pending=%s headers=%s body_len=%d body_head=%r",
                        frame.startline, frame.uri, frame.status, frame.mid,
                        mid, [f"{m:08x}" for m in self._pending.keys()],
                        frame.headers, len(frame.body), frame.body[:80],
                    )
        except asyncio.CancelledError:
            log.debug("LWP _read_loop 已取消 did=%s", self.device_id[:8])
            raise
        except Exception:
            log.exception("LWP _read_loop 異常終止 did=%s pending=%s",
                          self.device_id[:8], [f"{m:08x}" for m in self._pending.keys()])
            raise

"""扫码登录.

generateForLwpQrV2: 生成 lwpqr token, 用它拼出二维码内容
qrcodeLoginForLwp: 手机确认后取回完整登录凭证 (access_token 等)
二维码内容: http://qr.dingtalk.com/action/login?code=<lwpqr_UUID>
"""
from __future__ import annotations

import json
import logging

from . import consts
from .lwp.client import LwpClient
from .lwp.wire import pack, pack_values
from .models import AuthCredentials

log = logging.getLogger("dingtalkx.auth")


def history_json(uids: list[str]) -> str:
    return json.dumps(
        {"history_users": {"historyLoginUIds": uids, "localNumber": ""}},
        separators=(",", ":"),
    )


def qr_token_body(ticket: str) -> bytes:
    body = pack(ticket)
    if not body.startswith(b"\xda"):
        raise ValueError("ticket must be str16, not str8/bin")
    return body


def qr_login_body(token: str, ticket: str, fingerprint: str, mac: str,
                  uids: list[str]) -> bytes:
    """字段 11/18/20 都不能少, 顺序固定."""
    return pack_values(
        token,
        ticket,
        "Windows 10.0",
        "Windows 10.0 Native",
        {11: fingerprint, 18: [mac], 20: history_json(uids)},
    )


def qr_image_url(token: str) -> str:
    return consts.QR_LOGIN_URL + token


class QrLoginFlow:
    def __init__(self, client: LwpClient, device_ticket: str | None = None,
                 fingerprint: str | None = None, mac: str | None = None,
                 history_uids: list[str] | None = None):
        self.client = client
        self.device_ticket = device_ticket or consts.DEVICE_TICKET
        self.fingerprint = fingerprint or consts.DEVICE_FP
        self.mac = mac or consts.DEVICE_MAC
        self.history_uids = history_uids or list(consts.HISTORY_UIDS)
        self.qr_token = ""
        self.qr_url = ""
        self.raw_credentials = b""

    async def prepare(self) -> str:
        """登录页连接: /reg/init (414B 头, 无 dt) + generateForLwpQrV2."""
        c = self.client
        c.header_mode = "login"
        if len(c.device_id) != 32:
            raise ValueError("did length != 32")
        await c.request(consts.URI_REG_INIT, b"", profile="reg_init_short")
        body = qr_token_body(self.device_ticket)
        resp = await c.request(consts.URI_QR_GENERATE, body, profile="login")
        token = _decode_token(resp.body)
        log.info("QR prepare 結果 status=%s body_len=%d token_prefix=%r",
                 resp.status, len(resp.body), token[:24])
        if not token.startswith("lwpqr_"):
            log.error("QR token 被拒 status=%s body=%r", resp.status, resp.body[:120])
            raise RuntimeError(f"QR token rejected status={resp.status} body={resp.body[:80]!r}")
        self.qr_token = token
        self.qr_url = qr_image_url(token)
        return self.qr_url

    async def confirm(self) -> AuthCredentials:
        body = qr_login_body(
            self.qr_token, self.device_ticket, self.fingerprint, self.mac, self.history_uids,
        )
        log.info("QR confirm 發送請求 token_prefix=%r body_len=%d",
                 self.qr_token[:24], len(body))
        resp = await self.client.request(consts.URI_QR_LOGIN_CONFIRM, body, profile="login")
        raw = resp.body
        log.info("QR confirm 收到回應 status=%s raw_len=%d headers=%s",
                 resp.status, len(raw), resp.headers)
        if raw[:2] == b"\x1f\x8b":
            import zlib
            raw = zlib.decompressobj(31).decompress(raw)
            log.info("QR confirm gzip 解壓後 len=%d", len(raw))
        self.raw_credentials = raw
        creds = _creds_from_any(raw)
        if creds is None:
            log.error("QR confirm 憑證解析失敗 status=%s len=%d summary=%s",
                      resp.status, len(raw), summarize_lwp_body(raw))
            raise RuntimeError(f"qrcodeLoginForLwp status={resp.status} len={len(raw)} head={raw[:40]!r}")
        log.info("QR confirm 成功 uid=%s nick=%r has_token=%s expired_time=%s",
                 creds.uid, creds.nick, bool(creds.access_token), creds.expired_time)
        if creds.access_token:
            self.client.token = creds.access_token
        return creds

    async def run(self) -> AuthCredentials:
        await self.prepare()
        await self.client.wait_push_event(
            matcher=lambda topic, body: _match_lwpqr_event(body, "scan"))
        await self.client.wait_push_event(
            matcher=lambda topic, body: _match_lwpqr_event(body, "login"))
        return await self.confirm()


def _safe_preview(obj, depth: int = 0):
    """將 msgpack 解出的物件轉成安全摘要（遮罩長 token/敏感欄位）."""
    if depth > 3:
        return "..."
    if isinstance(obj, dict):
        out = {}
        for idx, (k, v) in enumerate(obj.items()):
            if idx >= 20:
                out["..."] = f"+{len(obj) - 20} keys"
                break
            ks = _as_text(k) or repr(k)
            # 欄位 7(secret) / 10(access_token) / 11(refresh_token) 僅記錄長度避免外洩
            if k in (7, 10, 11, b"7", b"10", b"11") or "token" in ks.lower() or "secret" in ks.lower():
                out[k] = f"<redacted len={len(v) if hasattr(v, '__len__') else '?'}>"
            else:
                out[k] = _safe_preview(v, depth + 1)
        return out
    if isinstance(obj, list):
        items = [_safe_preview(x, depth + 1) for x in obj[:10]]
        if len(obj) > 10:
            items.append(f"...+{len(obj) - 10}")
        return items
    if isinstance(obj, (bytes, bytearray)):
        if len(obj) <= 1024:
            try:
                txt = bytes(obj).decode("utf-8")
                if txt and all(ch.isprintable() or ch in "\r\n\t" for ch in txt):
                    return txt[:512] + (f"...(len={len(txt)})" if len(txt) > 512 else "")
            except UnicodeDecodeError:
                pass
        if len(obj) > 64:
            return f"<bytes len={len(obj)} head={bytes(obj[:16]).hex()}>"
        return f"<bytes len={len(obj)} hex={bytes(obj).hex()}>"
    if isinstance(obj, str) and len(obj) > 512:
        return obj[:512] + f"...(len={len(obj)})"
    return obj


def summarize_lwp_body(raw: bytes, max_len: int = 1200) -> str:
    """安全解析 LWP 回應或推送 body 供日誌診斷使用."""
    if not raw:
        return "<empty>"
    blob = raw
    note = ""
    if blob[:2] == b"\x1f\x8b":
        import zlib
        try:
            blob = zlib.decompressobj(31).decompress(blob)
            note = f"[gzip {len(raw)}->{len(blob)}B] "
        except Exception as e:
            return f"[gzip解壓失敗 {type(e).__name__}: {e}] len={len(raw)} head={raw[:24].hex()}"
    try:
        import msgpack
        unpacker = msgpack.Unpacker(raw=True, strict_map_key=False)
        unpacker.feed(blob)
        objs = [_safe_preview(o) for o in unpacker]
        if objs:
            s = note + repr(objs if len(objs) > 1 else objs[0])
            return s[:max_len] + ("..." if len(s) > max_len else "")
    except Exception as e:
        note += f"[msgpack解析異常 {type(e).__name__}: {e}] "
    return (note + f"len={len(blob)} head_hex={blob[:24].hex()} head_repr={blob[:80]!r}")[:max_len]


def parse_login_error(raw: bytes) -> dict | None:
    """從 qrcodeLoginForLwp 非憑證回應中擷取伺服器回傳的錯誤碼、提示訊息與驗證網址."""
    if not raw:
        return None
    blob = raw
    if blob[:2] == b"\x1f\x8b":
        import zlib
        try:
            blob = zlib.decompressobj(31).decompress(blob)
        except Exception:
            return None
    try:
        import msgpack
        unpacker = msgpack.Unpacker(raw=True, strict_map_key=False)
        unpacker.feed(blob)
        objs = list(unpacker)
    except Exception:
        return None
    if not objs:
        return None

    def _txt(v) -> str:
        if isinstance(v, (bytes, bytearray)):
            return bytes(v).decode("utf-8", errors="replace")
        return "" if v is None else str(v)

    first = objs[0]
    # 型態 1: status=200 風控/提示物件 {25: {1: code, 2: message, 3: type, 4: url}}
    if isinstance(first, dict) and 25 in first and isinstance(first[25], dict):
        info = first[25]
        return {
            "kind": "notice_25",
            "code": _txt(info.get(1)),
            "message": _txt(info.get(2)),
            "action_type": info.get(3),
            "url": _txt(info.get(4)),
            "raw": _safe_preview(first),
        }
    # 型態 2: status=400 業務錯誤物件 {1: '11019', 2: '二维码已失效...', 6: 'lippi-login'}
    if isinstance(first, dict) and (1 in first or 2 in first):
        return {
            "kind": "rpc_error",
            "code": _txt(first.get(1)),
            "message": _txt(first.get(2)),
            "domain": _txt(first.get(6)),
            "url": "",
            "raw": _safe_preview(objs),
        }
    return None


def _creds_from_any(raw: bytes):
    """200 文本帧或裸 msgpack 都认; 凭证在 body 里."""
    import msgpack
    sep = raw.find(b"\n\n")
    candidates = [("raw", raw)]
    if sep >= 0:
        candidates.append((f"after_sep@{sep}", raw[sep + 2:]))
    log.info("_creds_from_any 開始解析 raw_len=%d sep=%d head_hex=%s",
             len(raw), sep, raw[:24].hex())
    for label, blob in candidates:
        if blob[:2] == b"\x1f\x8b":
            import zlib
            try:
                orig_len = len(blob)
                blob = zlib.decompressobj(31).decompress(blob)
                log.info("_creds_from_any [%s] gzip 解壓 %dB -> %dB", label, orig_len, len(blob))
            except Exception as e:
                log.warning("_creds_from_any [%s] gzip 解壓失敗: %s: %s",
                            label, type(e).__name__, e)
                continue
        try:
            obj = msgpack.unpackb(blob, raw=False, strict_map_key=False)
        except Exception as e:
            log.warning("_creds_from_any [%s] msgpack.unpackb(raw=False) 失敗: %s: %s (len=%d head=%s)",
                        label, type(e).__name__, e, len(blob), blob[:24].hex())
            # 唯讀診斷：嘗試以 raw=True + Unpacker 查看實際結構（不改變原本解析行為）
            try:
                up = msgpack.Unpacker(raw=True, strict_map_key=False)
                up.feed(blob)
                diag_objs = list(up)
                log.warning("_creds_from_any [%s] 診斷 Unpacker(raw=True) 解出 %d 個物件: %s",
                            label, len(diag_objs),
                            [_safe_preview(o) for o in diag_objs[:3]])
            except Exception as e2:
                log.warning("_creds_from_any [%s] 診斷 Unpacker(raw=True) 亦失敗: %s: %s",
                            label, type(e2).__name__, e2)
            continue
        if isinstance(obj, dict) and (obj.get(10) or obj.get(3)):
            creds = AuthCredentials(obj)
            log.info("_creds_from_any [%s] 解析成功 keys=%s uid=%s nick=%r has_token=%s expired_time=%s",
                     label, list(obj.keys()), creds.uid, creds.nick,
                     bool(creds.access_token), creds.expired_time)
            return creds
        log.warning("_creds_from_any [%s] 解出結構缺少憑證欄位(3/10) type=%s preview=%s",
                    label, type(obj).__name__, _safe_preview(obj))
    log.error("_creds_from_any 所有候選區段均解析失敗 raw_len=%d", len(raw))
    return None


def _decode_token(body: bytes) -> str:
    if len(body) > 3 and body[0] == 0xDA:
        n = int.from_bytes(body[1:3], "big")
        return body[3:3 + n].decode()
    try:
        import msgpack
        obj = msgpack.unpackb(body, raw=False, strict_map_key=False)
        return obj if isinstance(obj, str) else body.decode()
    except Exception:
        return body.decode(errors="replace")


def _as_text(v):
    if isinstance(v, (bytes, bytearray)):
        try:
            return v.decode()
        except Exception:
            return ""
    return v if isinstance(v, str) else ""


def extract_lwpqr_events(push_body: bytes) -> list[dict]:
    """提取推送內容中所有 lwpqr 事件（供診斷日誌觀察 scan/login/cancel 等狀態）."""
    import msgpack
    events: list[dict] = []

    def _walk(obj):
        if isinstance(obj, dict):
            kind = _as_text(obj.get(1) if 1 in obj else obj.get(b"1"))
            ev = _as_text(obj.get(3) if 3 in obj else obj.get(b"3"))
            if kind == "lwpqr":
                events.append({
                    "kind": kind,
                    "event": ev,
                    "keys": list(obj.keys()),
                    "preview": _safe_preview(obj),
                })
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)
        elif isinstance(obj, (bytes, bytearray)) and len(obj) >= 2:
            try:
                inner = msgpack.unpackb(bytes(obj), raw=True, strict_map_key=False)
            except Exception:
                return
            if isinstance(inner, (dict, list)):
                _walk(inner)

    blobs = [push_body]
    sep = push_body.find(b"\n\n")
    if sep >= 0:
        blobs.append(push_body[sep + 2:])
    for blob in blobs:
        try:
            unpacker = msgpack.Unpacker(raw=True, strict_map_key=False)
            unpacker.feed(blob)
            for obj in unpacker:
                _walk(obj)
        except Exception as e:
            log.debug("extract_lwpqr_events 解包跳過: %s: %s", type(e).__name__, e)
            continue
    return events


def _match_lwpqr_event(push_body: bytes, event: str) -> bool:
    import msgpack
    blobs = [push_body]
    sep = push_body.find(b"\n\n")
    if sep >= 0:
        blobs.append(push_body[sep + 2:])
    for blob in blobs:
        try:
            unpacker = msgpack.Unpacker(raw=True, strict_map_key=False)
            unpacker.feed(blob)
            for obj in unpacker:
                if _walk_event(obj, event):
                    return True
        except Exception:
            continue
    return False


def _walk_event(obj, event: str) -> bool:
    if isinstance(obj, dict):
        kind = _as_text(obj.get(1) if 1 in obj else obj.get(b"1"))
        ev = _as_text(obj.get(3) if 3 in obj else obj.get(b"3"))
        if kind == "lwpqr" and ev == event:
            return True
        return any(_walk_event(v, event) for v in obj.values())
    if isinstance(obj, list):
        return any(_walk_event(v, event) for v in obj)
    if isinstance(obj, (bytes, bytearray)) and len(obj) >= 2:
        import msgpack
        try:
            inner = msgpack.unpackb(bytes(obj), raw=True, strict_map_key=False)
        except Exception:
            return False
        if isinstance(inner, (dict, list)):
            return _walk_event(inner, event)
    return False

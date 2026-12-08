"""账号注册表.

账号 = ~/.dingtalkx/accounts/<id>/ 目录:
  meta.json     {name, did, uid, nick, created}
  creds.msgpack 登录凭证
  settings.json 账号设置
id 用 uid (数字字符串).
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

log = logging.getLogger("dingtalkx.accounts")

BASE = os.path.join(os.path.expanduser("~"), ".dingtalkx", "accounts")
_ID = re.compile(r'^\d{4,20}$')


def _p(account_id: str, *rest: str) -> str:
    return os.path.join(BASE, account_id, *rest)


def normalize(account_id: str) -> str:
    account_id = str(account_id or '').strip()
    if not _ID.match(account_id):
        raise ValueError(f'账号 id 应为纯数字 uid: {account_id!r}')
    return account_id


def exists(account_id: str) -> bool:
    try:
        return os.path.isdir(_p(normalize(account_id)))
    except ValueError:
        return False


def list_all() -> list[dict]:
    out = []
    if not os.path.isdir(BASE):
        return out
    for name in sorted(os.listdir(BASE)):
        try:
            normalize(name)
        except ValueError:
            continue
        meta = read_meta(name)
        if meta:
            out.append({'id': name, **meta})
    return out


def read_meta(account_id: str) -> dict | None:
    try:
        p = _p(normalize(account_id), 'meta.json')
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (ValueError, OSError, json.JSONDecodeError) as e:
        log.warning("讀取 meta.json 失敗 account_id=%r: %s: %s", account_id, type(e).__name__, e)
        return None


def write_meta(account_id: str, meta: dict):
    account_id = normalize(account_id)
    os.makedirs(_p(account_id), exist_ok=True)
    meta = {'id': account_id, 'created': meta.get('created') or int(time.time()), **meta}
    p = _p(account_id, 'meta.json')
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    log.info("已寫入 meta.json account_id=%s path=%s uid=%s nick=%r has_token=%s",
             account_id, p, meta.get('uid'), meta.get('nick'), bool(meta.get('token')))


def delete(account_id: str):
    import shutil
    account_id = normalize(account_id)
    if os.path.isdir(_p(account_id)):
        shutil.rmtree(_p(account_id), ignore_errors=True)


def display_name(account_id: str) -> str:
    meta = read_meta(account_id) or {}
    return meta.get('name') or meta.get('nick') or f'账号 {account_id}'


# ---------- 凭证 ----------

def save_creds(account_id: str, raw: bytes, did: str, edition: str | None = None):
    """登录成功: 27KB 凭证 + meta 更新（同步持久化帳號所屬版本 edition）."""
    from .lwp.wire import resolve_edition
    log.info("save_creds 開始 account_id=%r raw_len=%d did=%s edition=%r",
             account_id, len(raw), (did or '')[:8], edition)
    try:
        account_id = normalize(account_id)
    except ValueError as e:
        log.error("save_creds 帳號 ID 校驗失敗 account_id=%r: %s", account_id, e)
        raise
    os.makedirs(_p(account_id), exist_ok=True)
    creds_path = _p(account_id, 'creds.msgpack')
    with open(creds_path, 'wb') as f:
        f.write(raw)
    log.info("save_creds 已寫入 creds.msgpack path=%s bytes=%d", creds_path, len(raw))
    try:
        import msgpack
        old = read_meta(account_id) or {}
        obj = msgpack.unpackb(raw, raw=False, strict_map_key=False)
        eff_edition = resolve_edition(edition or old.get('edition'))
        updated = {
            **old,
            'uid': str(obj.get(3) or account_id),
            'nick': obj.get(4) or '',
            'token': obj.get(10) or '',
            'token_expired': obj.get(12) or 0,
            'did': did,
            'edition': eff_edition,
        }
        write_meta(account_id, updated)
    except Exception:
        log.exception("save_creds 解析 raw 並寫入 meta.json 失敗 account_id=%s raw_len=%d head=%s",
                      account_id, len(raw), raw[:24].hex())


def load_creds(account_id: str) -> bytes:
    return open(_p(normalize(account_id), 'creds.msgpack'), 'rb').read()


def token_of(account_id: str) -> str:
    return (read_meta(account_id) or {}).get('token') or ''


def did_of(account_id: str) -> str:
    return (read_meta(account_id) or {}).get('did') or ''


def edition_of(account_id: str) -> str:
    """讀取帳號已持久化的版本 (cn / global)；舊帳號尚未標記時回傳空字串."""
    from .lwp.wire import normalize_edition
    return normalize_edition((read_meta(account_id) or {}).get('edition'))


def effective_edition(account_id: str) -> str:
    """取得帳號最終生效的版本（帳號已存版本 > 環境預設 > cn）."""
    from .lwp.wire import resolve_edition
    return resolve_edition(edition_of(account_id) or None)


def set_edition(account_id: str, edition: str) -> str:
    """更新並持久化帳號版本設定 (cn / global)."""
    from .lwp.wire import normalize_edition
    aid = normalize(account_id)
    ed = normalize_edition(edition, strict=True)
    if not ed:
        raise ValueError("edition 不可為空（僅支援 cn / global）")
    meta = read_meta(aid) or {'uid': aid}
    meta['edition'] = ed
    write_meta(aid, meta)
    log.info("已更新帳號版本 account_id=%s edition=%s", aid, ed)
    return ed


# ---------- 设置 ----------

def get_settings(account_id: str) -> dict:
    try:
        return json.load(open(_p(normalize(account_id), 'settings.json'), encoding='utf-8'))
    except (ValueError, OSError, json.JSONDecodeError):
        return {}


def set_settings(account_id: str, settings: dict):
    account_id = normalize(account_id)
    os.makedirs(_p(account_id), exist_ok=True)
    json.dump(settings, open(_p(account_id, 'settings.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)

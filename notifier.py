"""
Multi-channel notifications (zero third-party dependencies):
  - Windows 10/11 native desktop Toast (auto-skipped on Linux/cloud)
  - Discord Webhook (rich Embeds with thumbnail, price, and direct link)
  - LINE Messaging API (official Push / Broadcast API; batches per scan to save free quota)
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any
from xml.sax.saxutils import escape as xml_escape


def send_windows_toast(title: str, body: str, url: str = "") -> tuple[bool, str]:
    """
    Display a native Windows 10/11 Toast notification using PowerShell WinRT APIs.
    Uses UTF-16LE -EncodedCommand so Traditional Chinese and emoji render cleanly.
    """
    if sys.platform != "win32":
        return False, "非 Windows 環境已略過桌面通知"

    safe_title = xml_escape(title[:120])
    safe_body = xml_escape(body[:280])

    launch_attr = ""
    if url:
        safe_url = xml_escape(url, {'"': "&quot;"})
        launch_attr = f' activationType="protocol" launch="{safe_url}"'

    toast_xml = (
        f'<toast{launch_attr}>'
        f'<visual><binding template="ToastGeneric">'
        f'<text>{safe_title}</text>'
        f'<text>{safe_body}</text>'
        f'</binding></visual>'
        f'</toast>'
    )

    ps_xml = toast_xml.replace("'", "''")
    ps_script = f"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml('{ps_xml}')
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$appId = '{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
"""
    encoded = base64.b64encode(ps_script.encode("utf-16-le")).decode("ascii")
    try:
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return True, "ok"
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        return False, err or f"exit={proc.returncode}"
    except Exception as exc:
        return False, str(exc)


def send_discord_webhook(
    webhook_url: str,
    content: str = "",
    embeds: list[dict[str, Any]] | None = None,
) -> tuple[bool, str]:
    if not webhook_url:
        return False, "未設定 Discord Webhook URL"
    payload_obj: dict[str, Any] = {"username": "冠軍玩具特價監控"}
    if content:
        payload_obj["content"] = content[:1900]
    if embeds:
        payload_obj["embeds"] = embeds[:10]
    try:
        payload = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            webhook_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "ChampionToysMonitor/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        return False, f"HTTP {exc.code}: {detail}"
    except Exception as exc:
        return False, str(exc)


def send_line_messages(
    channel_access_token: str,
    user_id: str,
    texts: list[str],
) -> tuple[bool, str]:
    """
    Send 1 to 5 text message bubbles in a SINGLE official LINE Messaging API call.
    If user_id is provided, sends a Push message to that user/group.
    If user_id is empty, sends a Broadcast to all followers of the bot.
    """
    token = (channel_access_token or "").strip()
    uid = (user_id or "").strip()
    if not token:
        return False, "未設定 LINE Channel Access Token"

    cleaned = [t[:4900] for t in texts if t and t.strip()][:5]
    if not cleaned:
        return False, "空訊息"

    messages = [{"type": "text", "text": t} for t in cleaned]
    if uid:
        endpoint = "https://api.line.me/v2/bot/message/push"
        payload_obj: dict[str, Any] = {
            "to": uid,
            "messages": messages,
        }
    else:
        endpoint = "https://api.line.me/v2/bot/message/broadcast"
        payload_obj = {
            "messages": messages,
        }

    try:
        payload = json.dumps(payload_obj, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            endpoint,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "ChampionToysMonitor/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:200]
        return False, f"HTTP {exc.code}: {detail}"
    except Exception as exc:
        return False, str(exc)


def send_line_message(
    channel_access_token: str,
    user_id: str,
    text: str,
) -> tuple[bool, str]:
    return send_line_messages(channel_access_token, user_id, [text])


def _short_title(title: str) -> str:
    for prefix in (
        "【官網限定特價活動】不可合併 ",
        "【官網聖誕活動限定特價】不可合併 ",
        "【官網特價活動】不可合併 ",
    ):
        if title.startswith(prefix):
            return title[len(prefix) :]
    return title


def filter_events_for_notification(events: list[dict[str, Any]], cfg: dict[str, Any]) -> list[dict[str, Any]]:
    allowed_types: set[str] = set()
    if cfg.get("notify_on_restock", True):
        allowed_types.add("RESTOCK")
    if cfg.get("notify_on_new_item", False):
        allowed_types.add("NEW_ITEM")
    if cfg.get("notify_on_price_change", False):
        allowed_types.add("PRICE_CHANGE")
    if cfg.get("notify_on_sold_out", False):
        allowed_types.add("SOLD_OUT")

    keywords = [str(k).strip().lower() for k in (cfg.get("keyword_filters") or []) if str(k).strip()]

    matched: list[dict[str, Any]] = []
    for ev in events:
        if ev.get("event_type") not in allowed_types:
            continue
        if keywords:
            title_l = str(ev.get("title") or "").lower()
            if not any(kw in title_l for kw in keywords):
                continue
        matched.append(ev)
    return matched


def _build_discord_embeds(matched: list[dict[str, Any]]) -> list[dict[str, Any]]:
    color_map = {
        "RESTOCK": 0x22C55E,      # Green
        "NEW_ITEM": 0x38BDF8,     # Sky blue
        "PRICE_CHANGE": 0xF59E0B, # Amber
        "SOLD_OUT": 0xEF4444,     # Red
    }
    label_map = {
        "RESTOCK": "🟢 補貨開賣！",
        "NEW_ITEM": "🆕 新特價商品上架",
        "PRICE_CHANGE": "💲 特價價格變動",
        "SOLD_OUT": "🔴 商品轉為補貨中",
    }
    embeds: list[dict[str, Any]] = []
    for ev in matched:
        etype = ev.get("event_type", "")
        price_str = f"NT${ev['price']:,}" if ev.get("price") is not None else "未知"
        if ev.get("orig_price"):
            price_str = f"~~NT${ev['orig_price']:,}~~ **{price_str}**"
        fields = [
            {"name": "售價", "value": price_str, "inline": True},
            {"name": "變化", "value": f"{ev.get('old_value') or '-'} → {ev.get('new_value') or '-'}", "inline": True},
        ]
        if ev.get("created_at"):
            fields.append({"name": "建檔時間", "value": str(ev["created_at"])[:16], "inline": True})
        embed: dict[str, Any] = {
            "author": {"name": label_map.get(etype, "🔔 商品異動")},
            "title": _short_title(str(ev.get("title") or ""))[:240],
            "url": ev.get("url") or "",
            "color": color_map.get(etype, 0x38BDF8),
            "fields": fields,
            "footer": {"text": f"偵測時間 {ev.get('detected_at', '')}"},
        }
        if ev.get("photo_url"):
            embed["thumbnail"] = {"url": ev["photo_url"]}
        embeds.append(embed)
    return embeds


def _build_line_texts(matched: list[dict[str, Any]], max_chars: int = 4600) -> list[str]:
    """Pack ALL matched events into 1..N LINE text bubbles (<=4600 chars each, no 12-item cap)."""
    label_map = {
        "RESTOCK": "🟢 補貨開賣",
        "NEW_ITEM": "🆕 新上架",
        "PRICE_CHANGE": "💲 變價",
        "SOLD_OUT": "🔴 補貨中",
    }
    entries: list[str] = []
    for idx, ev in enumerate(matched, start=1):
        tag = label_map.get(ev.get("event_type", ""), "🔔 異動")
        price_txt = f"NT${ev['price']:,}" if ev.get("price") is not None else "價格未知"
        if ev.get("event_type") == "PRICE_CHANGE":
            price_txt = f"{ev.get('old_value')} → {ev.get('new_value')} 元"
        title = _short_title(str(ev.get("title") or ""))
        entries.append(f"\n{idx}. {tag}｜{price_txt}\n{title}\n{ev.get('url', '')}")

    header = f"【冠軍玩具特價通知】共 {len(matched)} 筆異動"
    chunks: list[str] = []
    current = header
    for entry in entries:
        if len(current) + len(entry) > max_chars and current != header:
            chunks.append(current)
            current = f"【冠軍玩具特價通知（續）】{entry}"
        else:
            current += entry
    if current:
        chunks.append(current)
    return chunks


def _build_line_text(matched: list[dict[str, Any]]) -> str:
    return "\n".join(_build_line_texts(matched))


def notify_events(events: list[dict[str, Any]], cfg: dict[str, Any]) -> list[int]:
    """Send notifications across enabled channels. Returns list of notified event IDs."""
    matched = filter_events_for_notification(events, cfg)
    if not matched:
        return []

    label_map = {
        "RESTOCK": "🟢 補貨開賣！",
        "NEW_ITEM": "🆕 新特價商品上架",
        "PRICE_CHANGE": "💲 特價價格變動",
        "SOLD_OUT": "🔴 商品轉為補貨中",
    }

    any_sent = False

    # 1. Windows Toast (local Windows only)
    if sys.platform == "win32" and bool(cfg.get("enable_windows_toast", True)):
        if len(matched) <= 3:
            for ev in matched:
                prefix = label_map.get(ev["event_type"], "🔔 商品異動")
                price_txt = f"NT${ev['price']:,}" if ev.get("price") is not None else "價格未知"
                body = f"{_short_title(ev['title'])}\n售價：{price_txt}"
                if ev["event_type"] == "PRICE_CHANGE":
                    body = f"{_short_title(ev['title'])}\n價格：{ev.get('old_value')} → {ev.get('new_value')}"
                ok, _ = send_windows_toast(prefix, body, ev.get("url", ""))
                any_sent = any_sent or ok
        else:
            restocks = [e for e in matched if e["event_type"] == "RESTOCK"]
            head = f"🟢 {len(restocks)} 件商品補貨開賣！" if restocks else f"🔔 偵測到 {len(matched)} 筆特價商品異動"
            preview = "\n".join(
                f"• {_short_title(e['title'])[:28]} ({e['price']}元)" if e.get("price") else f"• {_short_title(e['title'])[:32]}"
                for e in matched[:3]
            )
            if len(matched) > 3:
                preview += f"\n…及其他 {len(matched) - 3} 筆（請開啟儀表板查看）"
            ok, _ = send_windows_toast(head, preview, matched[0].get("url", ""))
            any_sent = any_sent or ok

    # 2. Discord Webhook (rich Embeds, automatically chunked in batches of 10 so ALL items display)
    webhook_url = str(cfg.get("discord_webhook_url") or "").strip()
    if webhook_url:
        all_embeds = _build_discord_embeds(matched)
        total_batches = (len(all_embeds) + 9) // 10
        for batch_idx in range(total_batches):
            start = batch_idx * 10
            end = min(start + 10, len(all_embeds))
            batch = all_embeds[start:end]
            content_hdr = (
                f"📢 共 **{len(all_embeds)}** 筆異動（第 {start + 1}～{end} 筆）"
                if total_batches > 1
                else ""
            )
            ok, detail = send_discord_webhook(webhook_url, content=content_hdr, embeds=batch)
            if not ok:
                print(f"[notifier] Discord 推播第 {batch_idx + 1}/{total_batches} 批失敗：{detail}", flush=True)
            any_sent = any_sent or ok
            if batch_idx + 1 < total_batches:
                time.sleep(0.8)

    # 3. LINE Messaging API (packs ALL items into up to 5 bubbles per Push call to show everything cleanly)
    line_token = str(cfg.get("line_channel_access_token") or "").strip()
    line_uid = str(cfg.get("line_user_id") or "").strip()
    if line_token:
        line_chunks = _build_line_texts(matched)
        for i in range(0, len(line_chunks), 5):
            ok, detail = send_line_messages(line_token, line_uid, line_chunks[i : i + 5])
            if not ok:
                print(f"[notifier] LINE 推播失敗：{detail}", flush=True)
            any_sent = any_sent or ok
            if i + 5 < len(line_chunks):
                time.sleep(0.5)

    if not any_sent:
        return []
    return [int(e["id"]) for e in matched if e.get("id") is not None]


def notify_rate_limit(cfg: dict[str, Any], message: str) -> None:
    """Optionally notify user when Cloudflare rate limit is hit."""
    if sys.platform == "win32" and bool(cfg.get("enable_windows_toast", True)):
        send_windows_toast("⚠️ 冠軍玩具監控觸發限流", message)
    webhook_url = str(cfg.get("discord_webhook_url") or "").strip()
    if webhook_url:
        send_discord_webhook(webhook_url, content=f"⚠️ **冠軍玩具監控觸發限流 / 安全驗證**\n{message}")


def send_test_notifications(cfg: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Test all configured notification channels and report per-channel results."""
    results: dict[str, dict[str, Any]] = {}
    cat_url = str(cfg.get("category_url") or "")

    if sys.platform == "win32" and bool(cfg.get("enable_windows_toast", True)):
        ok, detail = send_windows_toast(
            "🟢 冠軍玩具特價監控（測試通知）",
            "Windows 桌面通知測試成功！補貨開賣時將立即彈出提醒。",
            cat_url,
        )
        results["windows_toast"] = {"enabled": True, "ok": ok, "detail": detail}
    else:
        results["windows_toast"] = {"enabled": False, "ok": False, "detail": "未啟用或非 Windows 環境"}

    webhook_url = str(cfg.get("discord_webhook_url") or "").strip()
    if webhook_url:
        ok, detail = send_discord_webhook(
            webhook_url,
            embeds=[{
                "author": {"name": "🟢 冠軍玩具特價監控（測試通知）"},
                "title": "Discord Webhook 串接成功！",
                "url": cat_url,
                "description": "未來偵測到「補貨中 → 立即選購」時，會在這裡推播商品縮圖、隱藏售價與直達連結。",
                "color": 0x22C55E,
            }],
        )
        results["discord"] = {"enabled": True, "ok": ok, "detail": detail}
    else:
        results["discord"] = {"enabled": False, "ok": False, "detail": "未設定 DISCORD_WEBHOOK_URL"}

    line_token = str(cfg.get("line_channel_access_token") or "").strip()
    line_uid = str(cfg.get("line_user_id") or "").strip()
    if line_token:
        ok, detail = send_line_message(
            line_token,
            line_uid,
            f"🟢【冠軍玩具特價監控】LINE 通知測試成功！\n未來偵測到補貨開賣時會第一時間通知你。\n{cat_url}",
        )
        results["line"] = {"enabled": True, "ok": ok, "detail": detail}
    else:
        results["line"] = {"enabled": False, "ok": False, "detail": "未設定 LINE_CHANNEL_ACCESS_TOKEN"}

    return results

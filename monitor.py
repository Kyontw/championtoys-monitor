"""
ChampionToys Special Items Scheduled Monitor & Web Dashboard.

Supports BOTH modes from a single unified codebase & shared SQLite DB:
  1) Headless CLI / Scheduled background monitor:
       python monitor.py --daemon          # Continuous loop (P1 every 7m, Full every 60m)
       python monitor.py --once --page1    # Single Page 1 scan (for Windows Task Scheduler)
       python monitor.py --once --full     # Single full 6-page scan
  2) Interactive Local Web Dashboard:
       python monitor.py --web             # Web UI + background monitor together
       python monitor.py --web-only        # Web UI only (reads DB updated by daemon/Task Scheduler)
  3) Utilities:
       python monitor.py --test-notify     # Test Windows desktop toast notification
       python monitor.py --export-csv      # Export current DB to data/all_special_items.csv
"""

from __future__ import annotations

import argparse
import random
import signal
import sys
import threading
import time
import webbrowser
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from notifier import notify_events, notify_rate_limit, send_test_notifications
from scraper import RateLimitError, fetch_category_pages
from storage import MonitorStore, now_str
from web_ui import run_web_server

TZ_TAIPEI = timezone(timedelta(hours=8))
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "monitor.db"
CONFIG_PATH = BASE_DIR / "config.json"


class MonitorRunner:
    def __init__(self, store: MonitorStore):
        self.store = store
        self._scan_lock = threading.Lock()
        self._scan_running = False
        self._last_manual_scan_ts = 0.0
        self._backoff_until = 0.0
        self._scheduler_enabled = False
        self._next_scan_at: str | None = None
        self._stop_event = threading.Event()

    def run_scan(self, mode: str = "page1", respect_backoff: bool = False) -> dict[str, Any]:
        """Execute a single polite scan (page1 or full)."""
        if respect_backoff and time.time() < self._backoff_until:
            wait_min = int((self._backoff_until - time.time()) / 60) + 1
            msg = f"先前觸發限流冷卻中，尚餘約 {wait_min} 分鐘，本次略過。"
            print(f"[{now_str()}] {msg}", flush=True)
            return {"status": "cooldown", "message": msg}

        if not self._scan_lock.acquire(blocking=False):
            return {"status": "busy", "message": "目前已有掃描正在執行中，請稍候。"}

        self._scan_running = True
        started_at = now_str()
        full_scan = mode == "full"
        cfg = self.store.load_config()
        is_bootstrap = not self.store.has_any_products()

        try:
            print(
                f"[{started_at}] 開始掃描（模式：{'全部頁面' if full_scan else '第 1 頁最新上架'}）...",
                flush=True,
            )
            items, pages_scanned, total_reported = fetch_category_pages(
                category_url=cfg["category_url"],
                full_scan=full_scan,
                delay_min=float(cfg.get("page_delay_seconds_min", 2.0)),
                delay_max=float(cfg.get("page_delay_seconds_max", 4.0)),
                timeout=int(cfg.get("request_timeout_seconds", 20)),
            )

            res = self.store.upsert_scan_results(
                items=items,
                full_scan=full_scan,
                is_bootstrap=is_bootstrap,
            )
            counts = res["counts"]
            events = res["events"]

            notified_ids = notify_events(events, cfg) if not is_bootstrap else []
            if notified_ids:
                self.store.mark_events_notified(notified_ids)

            finished_at = now_str()
            note = "首次建立基準資料庫" if is_bootstrap else ""
            self.store.log_run(
                started_at=started_at,
                finished_at=finished_at,
                mode=mode,
                pages_scanned=pages_scanned,
                items_seen=len(items),
                total_reported=total_reported,
                counts=counts,
                status="ok",
                message=note,
            )
            print(
                f"[{finished_at}] 掃描完成：{pages_scanned} 頁 / {len(items)} 筆（官網總計 {total_reported}）｜"
                f"補貨開賣={counts['restock']}、新上架={counts['new']}、變價={counts['price_change']}、售罄={counts['sold_out']}"
                + (f"｜已發送 {len(notified_ids)} 筆通知" if notified_ids else ""),
                flush=True,
            )
            return {
                "status": "ok",
                "pages_scanned": pages_scanned,
                "items_seen": len(items),
                "total_reported": total_reported,
                "counts": counts,
                "notified": len(notified_ids),
            }

        except RateLimitError as exc:
            finished_at = now_str()
            # Cool down 30 minutes automatically on 429/Cloudflare challenge
            self._backoff_until = time.time() + 30 * 60
            self.store.log_run(
                started_at=started_at,
                finished_at=finished_at,
                mode=mode,
                pages_scanned=0,
                items_seen=0,
                total_reported=0,
                counts={},
                status="rate_limited",
                message=str(exc),
            )
            print(f"[{finished_at}] ⚠️ {exc}（自動冷卻 30 分鐘）", flush=True)
            notify_rate_limit(cfg, f"{exc}（已自動暫停掃描 30 分鐘）")
            return {"status": "rate_limited", "message": str(exc)}

        except Exception as exc:
            finished_at = now_str()
            self.store.log_run(
                started_at=started_at,
                finished_at=finished_at,
                mode=mode,
                pages_scanned=0,
                items_seen=0,
                total_reported=0,
                counts={},
                status="error",
                message=str(exc),
            )
            print(f"[{finished_at}] ❌ 掃描發生錯誤：{exc}", flush=True)
            return {"status": "error", "message": str(exc)}

        finally:
            self._scan_running = False
            self._scan_lock.release()

    def trigger_async_scan(self, mode: str) -> tuple[bool, str]:
        if self._scan_running:
            return False, "目前已有掃描執行中，請稍候完成。"
        if time.time() - self._last_manual_scan_ts < 15:
            return False, "手動掃描冷卻中（15 秒內請勿重複點擊，避免觸發限流）。"
        self._last_manual_scan_ts = time.time()
        t = threading.Thread(target=self.run_scan, args=(mode, False), daemon=True)
        t.start()
        return True, f"已開始掃描（{'全部 6 頁' if mode == 'full' else '第 1 頁'}）…"

    def get_scheduler_status(self) -> dict[str, Any]:
        cfg = self.store.load_config()
        return {
            "enabled": self._scheduler_enabled,
            "scan_running": self._scan_running,
            "page1_interval_minutes": cfg.get("page1_interval_minutes", 7),
            "full_scan_interval_minutes": cfg.get("full_scan_interval_minutes", 60),
            "next_scan_at": self._next_scan_at,
        }

    def scheduler_loop(self, initial_full: bool = True) -> None:
        self._scheduler_enabled = True
        last_full_ts = 0.0

        # If DB is empty or initial_full requested, do an initial full scan first
        if initial_full or not self.store.has_any_products():
            res = self.run_scan("full", respect_backoff=True)
            if res.get("status") == "ok":
                last_full_ts = time.time()

        while not self._stop_event.is_set():
            cfg = self.store.load_config()
            p1_sec = max(180, int(cfg.get("page1_interval_minutes", 7)) * 60)
            full_sec = max(900, int(cfg.get("full_scan_interval_minutes", 60)) * 60)

            # Add polite random jitter (+0~45s) so requests don't fire on exact robotic ticks
            jitter = random.randint(0, 45)
            wait_sec = p1_sec + jitter
            next_dt = datetime.now(TZ_TAIPEI) + timedelta(seconds=wait_sec)
            self._next_scan_at = next_dt.strftime("%H:%M:%S")

            if self._stop_event.wait(wait_sec):
                break

            due_full = (time.time() - last_full_ts) >= full_sec
            mode = "full" if due_full else "page1"
            res = self.run_scan(mode, respect_backoff=True)
            if due_full and res.get("status") == "ok":
                last_full_ts = time.time()

    def stop(self) -> None:
        self._stop_event.set()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="冠軍玩具「活動特價商品」定時查詢器（支援純背景模式與本機網頁儀表板）"
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--once", action="store_true", help="執行單次掃描後結束（適合測試或 Windows 工作排程器）")
    mode_group.add_argument("--daemon", action="store_true", help="純背景定時循環監控（不啟動網頁介面）")
    mode_group.add_argument("--web", action="store_true", help="同時啟動本機網頁儀表板與背景定時監控")
    mode_group.add_argument("--web-only", action="store_true", help="僅啟動本機網頁儀表板（不執行排程掃描）")
    mode_group.add_argument("--test-notify", action="store_true", help="發送一則測試 Windows 桌面通知")
    mode_group.add_argument("--export-csv", action="store_true", help="匯出目前資料庫為 Excel 相容 CSV 檔")

    parser.add_argument("--full", action="store_true", help="搭配 --once 使用：掃描全部頁面（預設僅掃第 1 頁）")
    parser.add_argument("--page1", action="store_true", help="搭配 --once 使用：僅掃描第 1 頁")
    parser.add_argument("--state-json", type=str, default=None, help="雲端無狀態執行用（如 GitHub Actions）：啟動前載入、完成後匯出精簡 JSON 狀態檔")
    parser.add_argument("--no-browser", action="store_true", help="搭配 --web / --web-only 使用：不自動開啟瀏覽器")
    parser.add_argument("--host", type=str, default=None, help="覆蓋網頁儀表板監聽位址（Docker/雲端請設 0.0.0.0）")
    parser.add_argument("--port", type=int, default=None, help="覆蓋網頁儀表板埠號（預設讀 PORT 環境變數或 config.json）")
    args = parser.parse_args()

    store = MonitorStore(DB_PATH, CONFIG_PATH)
    state_json_path = Path(args.state_json) if args.state_json else None
    if state_json_path and state_json_path.exists() and not store.has_any_products():
        loaded = store.import_state_json(state_json_path)
        print(f"[{now_str()}] 已從 {state_json_path} 載入 {loaded} 筆基準商品狀態。", flush=True)

    runner = MonitorRunner(store)
    cfg = store.load_config()

    if args.test_notify:
        results = send_test_notifications(cfg)
        for ch, info in results.items():
            state = "✅ 成功" if info["ok"] else ("⏭️ 略過" if not info["enabled"] else "❌ 失敗")
            print(f"  - {ch}: {state} ({info['detail']})")
        any_enabled = any(v["enabled"] for v in results.values())
        any_ok = any(v["ok"] for v in results.values())
        return 0 if (any_ok or not any_enabled) else 1

    if args.export_csv:
        out = store.export_csv(DATA_DIR / "all_special_items.csv")
        print(f"已匯出 CSV：{out}")
        return 0

    if args.once:
        scan_mode = "full" if args.full else "page1"
        res = runner.run_scan(scan_mode)
        if state_json_path and res.get("status") == "ok":
            store.export_state_json(state_json_path)
            print(f"[{now_str()}] 已更新雲端狀態檔：{state_json_path}", flush=True)
        return 0 if res.get("status") == "ok" else 1

    # Handle Ctrl+C gracefully
    def _sig_handler(signum: int, frame: Any) -> None:
        print("\n收到中止訊號，正在關閉監控程式...", flush=True)
        runner.stop()
        sys.exit(0)

    signal.signal(signal.SIGINT, _sig_handler)
    signal.signal(signal.SIGTERM, _sig_handler)

    if args.daemon:
        print("==================================================", flush=True)
        print("  冠軍玩具特價商品 定時監控（純背景模式）", flush=True)
        print(f"  資料庫：{DB_PATH}", flush=True)
        print(f"  設定檔：{CONFIG_PATH}", flush=True)
        print("  按 Ctrl+C 可隨時停止", flush=True)
        print("==================================================", flush=True)
        runner.scheduler_loop(initial_full=not store.has_any_products())
        return 0

    # Default or --web / --web-only
    host = str(args.host or cfg.get("web_host", "127.0.0.1"))
    port = int(args.port or cfg.get("web_port", 8765))
    url = f"http://{host}:{port}"

    if not args.web_only:
        sched_thread = threading.Thread(
            target=runner.scheduler_loop,
            kwargs={"initial_full": not store.has_any_products()},
            daemon=True,
        )
        sched_thread.start()

    server = run_web_server(
        store=store,
        host=host,
        port=port,
        trigger_scan_fn=runner.trigger_async_scan,
        scheduler_status_fn=runner.get_scheduler_status,
    )
    print("==================================================", flush=True)
    print(f"  冠軍玩具特價商品 網頁儀表板已啟動：{url}", flush=True)
    print(f"  背景定時監控：{'啟用' if not args.web_only else '停用 (--web-only)'}", flush=True)
    print("  按 Ctrl+C 可關閉伺服器", flush=True)
    print("==================================================", flush=True)

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

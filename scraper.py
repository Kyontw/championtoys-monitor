"""
BVShop category SSR scraper for championtoys142000.bvshop.tw.

Extracts all product metadata (including hidden prices, stock quantity,
route creation timestamp, and image upload timestamp) directly from each
category page's SSR <script id="__NUXT_DATA__"> payload.

Only 1 request is needed for Page 1, and ~6 polite requests for the entire
category — avoiding per-item scraping and respecting rate limits.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, asdict
from datetime import datetime, timezone, timedelta
from typing import Any

TZ_TAIPEI = timezone(timedelta(hours=8))

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

BOT_CHECK_MARKERS = (
    "正在執行安全驗證",
    "Just a moment...",
    "cf-browser-verification",
    "challenges.cloudflare.com",
    "Attention Required! | Cloudflare",
)

ROUTE_TS_RE = re.compile(r"^2602([0-9a-fA-F]{8})[0-9a-fA-F]{5}$")
IMG_TS_RE = re.compile(r"/2602_([0-9a-fA-F]{8})[0-9a-fA-F]{5}\.")
NUXT_SCRIPT_RE = re.compile(
    r'<script[^>]*id=["\']__NUXT_DATA__["\'][^>]*>(.*?)</script>',
    re.DOTALL,
)


class RateLimitError(RuntimeError):
    """Raised when HTTP 429, 403, or Cloudflare bot challenge is encountered."""


@dataclass
class ProductItem:
    route: str
    prod_id: int | None
    title: str
    url: str
    page: int
    page_order: int
    in_stock: bool
    quantity: int
    status_text: str
    price: int | None
    orig_price: int | None
    hide_price: bool
    limit_max: int | None
    photo_url: str | None
    created_at: str | None
    img_uploaded_at: str | None
    listing_at: str | None
    tags: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def decode_route_timestamp(route: str) -> str | None:
    """Decode PHP uniqid() timestamp from 2602<8-hex-sec><5-hex-usec> route."""
    m = ROUTE_TS_RE.match(route or "")
    if not m:
        return None
    ts = int(m.group(1), 16)
    return datetime.fromtimestamp(ts, tz=TZ_TAIPEI).strftime("%Y-%m-%d %H:%M:%S")


def decode_image_timestamp(photo_url: str | None) -> str | None:
    """Decode PHP uniqid() timestamp from image filename 2602_<8-hex><5-hex>.*."""
    if not photo_url:
        return None
    m = IMG_TS_RE.search(photo_url)
    if not m:
        return None
    ts = int(m.group(1), 16)
    return datetime.fromtimestamp(ts, tz=TZ_TAIPEI).strftime("%Y-%m-%d %H:%M:%S")


def fetch_html_via_curl(url: str, timeout: int = 20) -> str:
    """Fetch a single URL using system curl (curl.exe on Windows, curl on Linux/macOS)."""
    curl_bin = shutil.which("curl.exe") or shutil.which("curl")
    if not curl_bin:
        raise RuntimeError("找不到系統 curl 執行檔，請確認環境已安裝 curl。")

    cmd = [
        curl_bin,
        "-sS",
        "-L",
        "--compressed",
        "--max-time",
        str(timeout),
        "-A",
        DEFAULT_USER_AGENT,
        "-H",
        "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "-H",
        "Accept-Language: zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
        "-w",
        "\n__CURL_HTTP_STATUS__:%{http_code}",
        url,
    ]
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "timeout": timeout + 10,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(cmd, **kwargs)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"curl 連線失敗 (code={proc.returncode}): {err}")

    raw = proc.stdout.decode("utf-8", errors="replace")
    marker = "\n__CURL_HTTP_STATUS__:"
    idx = raw.rfind(marker)
    if idx == -1:
        raise RuntimeError("無法讀取 HTTP 狀態碼")

    body = raw[:idx]
    status_str = raw[idx + len(marker) :].strip()
    try:
        http_code = int(status_str)
    except ValueError:
        http_code = 0

    if http_code in (429, 403, 503):
        raise RateLimitError(f"網站回應 HTTP {http_code}（觸發頻率限制或安全檢查），已立即停止本次掃描。")

    if http_code != 200:
        raise RuntimeError(f"非預期的 HTTP 狀態碼：{http_code}")

    head_sample = body[:8000]
    for m_text in BOT_CHECK_MARKERS:
        if m_text in head_sample:
            raise RateLimitError("偵測到 Cloudflare 安全驗證頁，已立即停止本次掃描（不嘗試繞過）。")

    return body


def _devalue_resolve(arr: list[Any], idx: int, memo: dict[int, Any], depth: int = 0) -> Any:
    """Resolve Nuxt 3 devalue JSON payload references safely."""
    if not isinstance(idx, int) or idx < 0 or idx >= len(arr):
        return idx
    if depth > 12:
        return None
    if idx in memo:
        return memo[idx]

    val = arr[idx]
    if isinstance(val, list):
        # Nuxt 3 special tagged wrappers
        if len(val) == 2 and isinstance(val[0], str):
            tag, inner = val[0], val[1]
            if tag in ("Reactive", "ShallowReactive", "Ref", "ShallowRef", "NuxtError"):
                res = _devalue_resolve(arr, inner, memo, depth + 1)
                memo[idx] = res
                return res
            if tag in ("EmptyRef", "EmptyShallowRef"):
                memo[idx] = None
                return None
            if tag == "Set" and isinstance(inner, list):
                res = [_devalue_resolve(arr, x, memo, depth + 1) for x in inner]
                memo[idx] = res
                return res
        out_list: list[Any] = []
        memo[idx] = out_list
        for x in val:
            if isinstance(x, int) and 0 <= x < len(arr):
                out_list.append(_devalue_resolve(arr, x, memo, depth + 1))
            else:
                out_list.append(x)
        return out_list

    if isinstance(val, dict):
        out_dict: dict[str, Any] = {}
        memo[idx] = out_dict
        for k, v in val.items():
            if isinstance(v, int) and 0 <= v < len(arr):
                out_dict[k] = _devalue_resolve(arr, v, memo, depth + 1)
            else:
                out_dict[k] = v
        return out_dict

    return val


def _to_int_or_none(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def parse_category_html(html: str, page_num: int, base_origin: str = "https://championtoys142000.bvshop.tw") -> tuple[list[ProductItem], dict[str, int]]:
    """Parse category SSR HTML and return (products, pagination_info)."""
    m = NUXT_SCRIPT_RE.search(html)
    if not m:
        raise RuntimeError("找不到 __NUXT_DATA__ 區塊，網站結構可能已變更。")

    arr = json.loads(m.group(1))
    if not isinstance(arr, list):
        raise RuntimeError("__NUXT_DATA__ 格式非預期（非陣列）。")

    container_idx = None
    for i, el in enumerate(arr):
        if isinstance(el, dict) and "products" in el and "lastPage" in el and "total" in el:
            container_idx = i
            break

    if container_idx is None:
        raise RuntimeError("在 __NUXT_DATA__ 中找不到商品列表容器。")

    memo: dict[int, Any] = {}
    container = _devalue_resolve(arr, container_idx, memo)
    raw_products = container.get("products") or []
    pagination = {
        "current_page": _to_int_or_none(container.get("currentPage")) or page_num,
        "last_page": _to_int_or_none(container.get("lastPage")) or 1,
        "total": _to_int_or_none(container.get("total")) or len(raw_products),
    }

    items: list[ProductItem] = []
    for order_idx, p in enumerate(raw_products, start=1):
        if not isinstance(p, dict):
            continue
        route = str(p.get("route") or "").strip()
        if not route:
            continue
        title = str(p.get("title") or "").strip()
        qty = _to_int_or_none(p.get("quantity")) or 0
        order_oos = _to_int_or_none(p.get("order_out_of_stock")) or 0
        in_stock = qty > 0 or order_oos == 1
        soldout_hint = str(p.get("soldout_hint") or "補貨中").strip() or "補貨中"
        status_text = "立即選購" if in_stock else soldout_hint

        base_price = _to_int_or_none(p.get("price"))
        spec_price = _to_int_or_none(p.get("special_price"))
        buy_price = _to_int_or_none(p.get("buy_price"))
        shown_price = _to_int_or_none(p.get("shownPrice"))
        shown_orig = _to_int_or_none(p.get("shownOriginPrice"))

        eff_price = buy_price if buy_price is not None else (spec_price if spec_price is not None else (shown_price if shown_price is not None else base_price))
        orig_price = None
        cand_orig = base_price if base_price is not None else shown_orig
        if cand_orig is not None and eff_price is not None and cand_orig > eff_price:
            orig_price = cand_orig

        photo_url = p.get("photo")
        if not photo_url and isinstance(p.get("photos"), list) and p["photos"]:
            first_photo = p["photos"][0]
            if isinstance(first_photo, dict):
                photo_url = first_photo.get("url")
        photo_url = str(photo_url) if photo_url else None

        raw_tags = p.get("product_tags") or []
        tag_names = [
            str(t.get("title")).strip()
            for t in raw_tags
            if isinstance(t, dict) and t.get("title")
        ]

        listing_at = p.get("listing_at")
        listing_at_str = str(listing_at) if listing_at else None

        items.append(
            ProductItem(
                route=route,
                prod_id=_to_int_or_none(p.get("id")),
                title=title,
                url=f"{base_origin}/item/{route}",
                page=pagination["current_page"],
                page_order=order_idx,
                in_stock=in_stock,
                quantity=qty,
                status_text=status_text,
                price=eff_price,
                orig_price=orig_price,
                hide_price=bool(p.get("hide_price")),
                limit_max=_to_int_or_none(p.get("limit_max")),
                photo_url=photo_url,
                created_at=decode_route_timestamp(route),
                img_uploaded_at=decode_image_timestamp(photo_url),
                listing_at=listing_at_str,
                tags=", ".join(tag_names),
            )
        )

    return items, pagination


def build_category_page_url(category_url: str, page: int, sort_type: str = "") -> str:
    base = category_url.split("?")[0]
    return f"{base}?filters=&keyword=&page={page}&price=&sortType={sort_type}"


def fetch_category_pages(
    category_url: str,
    full_scan: bool = False,
    delay_min: float = 2.0,
    delay_max: float = 4.0,
    timeout: int = 20,
) -> tuple[list[ProductItem], int, int]:
    """
    Fetch page 1 (or all pages if full_scan=True) politely.

    Returns: (items, pages_scanned, total_reported_by_site)
    """
    all_items: list[ProductItem] = []
    seen_routes: set[str] = set()

    url1 = build_category_page_url(category_url, 1)
    html1 = fetch_html_via_curl(url1, timeout=timeout)
    items1, pag = parse_category_html(html1, 1)
    for it in items1:
        if it.route not in seen_routes:
            seen_routes.add(it.route)
            all_items.append(it)

    pages_scanned = 1
    last_page = pag["last_page"] if full_scan else 1
    total_reported = pag["total"]

    for page in range(2, last_page + 1):
        sleep_sec = random.uniform(max(1.0, delay_min), max(delay_min, delay_max))
        time.sleep(sleep_sec)
        url_p = build_category_page_url(category_url, page)
        html_p = fetch_html_via_curl(url_p, timeout=timeout)
        items_p, _ = parse_category_html(html_p, page)
        pages_scanned += 1
        for it in items_p:
            if it.route not in seen_routes:
                seen_routes.add(it.route)
                all_items.append(it)

    return all_items, pages_scanned, total_reported

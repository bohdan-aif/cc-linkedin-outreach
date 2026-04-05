#!/usr/bin/env python3
"""
Vayne.io API client — LinkedIn Sales Navigator scraping, contact enrichment,
and single profile/company scraping.

Usage as module:
    from vayne_client import check_credits, create_order, wait_for_order
    print(check_credits())

Usage standalone:
    python3 vayne_client.py credits
    python3 vayne_client.py check-url "https://linkedin.com/sales/search/..."
    python3 vayne_client.py auth-status
"""

import os
import sys
import time
import threading
import httpx
from dotenv import load_dotenv

from pathlib import Path
_env = Path(__file__).resolve().parents[1] / ".env"
if not _env.exists():
    _env = Path.home() / ".env"
load_dotenv(_env)

VAYNE_API_KEY = os.getenv("VAYNE_API_KEY")
VAYNE_BASE_URL = "https://www.vayne.io/api"
HEADERS = {
    "Authorization": f"Bearer {VAYNE_API_KEY}",
    "Content-Type": "application/json",
}

# Rate limiting: 5 requests/sec burst
_last_call_time = 0.0
_lock = threading.Lock()


def _rate_limit():
    global _last_call_time
    with _lock:
        now = time.time()
        elapsed = now - _last_call_time
        if elapsed < 0.2:
            time.sleep(0.2 - elapsed)
        _last_call_time = time.time()


def _api_call(method, endpoint, json_data=None):
    """Make a Vayne API call with rate limiting and retries."""
    _rate_limit()
    url = f"{VAYNE_BASE_URL}{endpoint}"

    for attempt in range(3):
        try:
            resp = httpx.request(
                method, url, headers=HEADERS, json=json_data, timeout=60.0
            )

            if resp.status_code == 429:
                retry_after = int(resp.headers.get("Retry-After", 2 ** (attempt + 1)))
                print(f"  Rate limited, waiting {retry_after}s...")
                time.sleep(retry_after)
                continue

            if resp.status_code >= 500 and attempt < 2:
                wait = 2 ** (attempt + 1)
                print(f"  Server error {resp.status_code}, retrying in {wait}s...")
                time.sleep(wait)
                continue

            if resp.status_code >= 400:
                error_body = resp.text[:300]
                print(f"  API Error {resp.status_code}: {error_body}")
                return {"error": True, "status": resp.status_code, "detail": error_body}

            return resp.json()

        except httpx.TimeoutException:
            if attempt < 2:
                print(f"  Timeout, retrying ({attempt + 1}/3)...")
                time.sleep(2 ** attempt)
                continue
            print("  Failed after 3 timeout retries")
            return {"error": True, "status": 0, "detail": "Timeout after 3 retries"}

    return {"error": True, "status": 429, "detail": "Rate limited after 3 retries"}


# ── Credits ──────────────────────────────────────────────────────────────────

def check_credits():
    """Get available credits and daily limits."""
    return _api_call("GET", "/credits")


# ── URL Checks ───────────────────────────────────────────────────────────────

def check_url(sales_nav_url):
    """Validate a Sales Navigator URL and get prospect count. Does not consume credits."""
    return _api_call("POST", "/url_checks", {"url": sales_nav_url})


# ── Orders (Sales Nav scraping) ──────────────────────────────────────────────

def create_order(url, name=None, limit=None, email_enrichment=False,
                 saved_search=False, export_format="advanced", secondary_webhook=""):
    """Create a new scraping order from a Sales Nav URL."""
    payload = {"url": url, "email_enrichment": email_enrichment,
               "export_format": export_format}
    if name:
        payload["name"] = name
    if limit is not None:
        payload["limit"] = limit
    if saved_search:
        payload["saved_search"] = True
    if secondary_webhook:
        payload["secondary_webhook"] = secondary_webhook
    return _api_call("POST", "/orders", payload)


def list_orders():
    """List all non-expired orders (most recent first, max 100)."""
    return _api_call("GET", "/orders")


def get_order(order_id):
    """Get order details and status."""
    return _api_call("GET", f"/orders/{order_id}")


def generate_export(order_id, export_format="advanced"):
    """Trigger CSV export generation for a completed order."""
    return _api_call("POST", f"/orders/{order_id}/export",
                     {"export_format": export_format})


def download_export(file_url, output_path):
    """Download an export CSV file."""
    print(f"  Downloading export to {output_path}...")
    resp = httpx.get(file_url, timeout=120.0, follow_redirects=True)
    resp.raise_for_status()
    with open(output_path, "wb") as f:
        f.write(resp.content)
    print(f"  Downloaded {len(resp.content)} bytes")
    return output_path


def wait_for_order(order_id, poll_interval=30, timeout=900):
    """Poll until an order reaches 'finished' or 'failed' status."""
    start = time.time()
    while time.time() - start < timeout:
        result = get_order(order_id)
        if "error" in result:
            return result

        order = result.get("order", result)
        status = order.get("scraping_status", "")
        scraped = order.get("scraped", 0)
        total = order.get("total", order.get("limit", "?"))
        print(f"  Order {order_id}: {status} ({scraped}/{total})")

        if status == "finished":
            return result
        if status == "failed":
            print(f"  Order {order_id} failed")
            return result

        time.sleep(poll_interval)

    print(f"  Order {order_id} timed out after {timeout}s")
    return {"error": True, "status": 0, "detail": f"Timeout after {timeout}s"}


# ── Contact Finder (email/phone enrichment) ──────────────────────────────────

def find_contact(linkedin_url=None, first_name=None, last_name=None,
                 company_domain=None, enrichment_type="email_only", webhook_url=None):
    """Submit a contact enrichment request.
    - email_only: requires first_name, last_name, company_domain
    - phone_only: requires linkedin_url
    - both: requires all fields
    """
    payload = {"enrichment_type": enrichment_type}
    if linkedin_url:
        payload["linkedin_url"] = linkedin_url
    if first_name:
        payload["first_name"] = first_name
    if last_name:
        payload["last_name"] = last_name
    if company_domain:
        payload["company_domain"] = company_domain
    if webhook_url:
        payload["webhook_url"] = webhook_url
    return _api_call("POST", "/contact_finders", payload)


def list_contact_finders():
    """List recent contact finder requests (max 100)."""
    return _api_call("GET", "/contact_finders")


def get_contact_finder(finder_id):
    """Get contact finder result and status."""
    return _api_call("GET", f"/contact_finders/{finder_id}")


def wait_for_contact_finder(finder_id, poll_interval=5, timeout=120):
    """Poll until a contact finder request completes."""
    start = time.time()
    while time.time() - start < timeout:
        result = get_contact_finder(finder_id)
        if "error" in result:
            return result

        cf = result.get("contact_finder", result)
        status = cf.get("status", "")

        if status == "completed":
            return result
        if status == "failed":
            return result

        time.sleep(poll_interval)

    return {"error": True, "status": 0, "detail": f"Timeout after {timeout}s"}


# ── LinkedIn Scrapings (single profile/company) ─────────────────────────────

def scrape_profile(linkedin_url):
    """Scrape a single LinkedIn profile (costs 18 credits). Synchronous - blocks 5-15s."""
    return _api_call("POST", "/linkedin_scrapings", {"url": linkedin_url})


def scrape_company(linkedin_url):
    """Scrape a single LinkedIn company page (costs 9 credits). Synchronous - blocks 5-15s."""
    return _api_call("POST", "/linkedin_scrapings", {"url": linkedin_url})


# ── LinkedIn Authentication ──────────────────────────────────────────────────

def check_linkedin_auth():
    """Check LinkedIn authentication status and cookie validity."""
    return _api_call("GET", "/linkedin_authentication")


def update_linkedin_cookie(cookie):
    """Update the LinkedIn session cookie."""
    return _api_call("PATCH", "/linkedin_authentication",
                     {"linkedin_cookie": cookie})


# ── CLI ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 vayne_client.py <command> [args]")
        print("Commands: credits, auth-status, check-url <url>, list-orders, get-order <id>")
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "credits":
        import json
        print(json.dumps(check_credits(), indent=2))

    elif cmd == "auth-status":
        import json
        print(json.dumps(check_linkedin_auth(), indent=2))

    elif cmd == "check-url" and len(sys.argv) > 2:
        import json
        print(json.dumps(check_url(sys.argv[2]), indent=2))

    elif cmd == "list-orders":
        import json
        print(json.dumps(list_orders(), indent=2))

    elif cmd == "get-order" and len(sys.argv) > 2:
        import json
        print(json.dumps(get_order(sys.argv[2]), indent=2))

    elif cmd == "list-contacts":
        import json
        print(json.dumps(list_contact_finders(), indent=2))

    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)

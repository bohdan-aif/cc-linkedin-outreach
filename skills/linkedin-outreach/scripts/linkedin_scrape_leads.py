#!/usr/bin/env python3
"""
LinkedIn lead scraper — scrapes leads from a LinkedIn Sales Navigator URL
via Vayne.io API, optionally enriches emails, and outputs a CSV.

Usage:
    python3 linkedin_scrape_leads.py --url "https://linkedin.com/sales/search/..." --name "Target Company"
    python3 linkedin_scrape_leads.py --url "..." --limit 100 --enrich-emails
    python3 linkedin_scrape_leads.py --url "..." --name "Recruiters NYC" --export-format simple
"""

import os
import sys
import csv
import json
import time
import argparse
from dotenv import load_dotenv

load_dotenv("workflows/.env")

# Force unbuffered output
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vayne_client import (
    check_credits, check_url, create_order, wait_for_order,
    generate_export, download_export, get_order,
    find_contact, wait_for_contact_finder
)

BASE_DIR = "outreach"


def scrape_leads(url, name=None, limit=None, enrich_emails=False,
                 export_format="advanced", output_dir=None):
    """Full pipeline: validate URL -> create order -> wait -> export -> download -> parse."""

    output_dir = output_dir or BASE_DIR

    # 1. Check credits
    print("\n[1/6] Checking Vayne credits...")
    creds = check_credits()
    if "error" in creds:
        print(f"  Failed to check credits: {creds}")
        return None
    print(f"  Credits available: {creds['credit_available']}")
    print(f"  Daily lead limit remaining: {creds['daily_limit_leads']}")

    # 2. Validate URL and get prospect count
    print("\n[2/6] Validating Sales Navigator URL...")
    url_check = check_url(url)
    if "error" in url_check:
        print(f"  Invalid URL: {url_check}")
        return None
    total = url_check.get("total", 0)
    order_type = url_check.get("type", "leads")
    print(f"  Found {total} {order_type} matching this search")

    if limit and limit < total:
        print(f"  Limiting to {limit} (of {total})")
    elif not limit:
        limit = total

    if limit > creds["daily_limit_leads"]:
        print(f"  WARNING: Requesting {limit} but daily limit is {creds['daily_limit_leads']}")

    # 3. Create order
    order_name = name or f"linkedin-{int(time.time())}"
    print(f"\n[3/6] Creating order '{order_name}' for {limit} {order_type}...")
    order_result = create_order(
        url=url,
        name=order_name,
        limit=limit,
        email_enrichment=enrich_emails,
        export_format=export_format
    )
    if "error" in order_result:
        print(f"  Failed to create order: {order_result}")
        return None

    order = order_result.get("order", order_result)
    order_id = order["id"]
    print(f"  Order created: ID={order_id}, status={order.get('scraping_status')}")

    # 4. Wait for completion
    print(f"\n[4/6] Waiting for order to complete (polling every 30s)...")
    result = wait_for_order(order_id, poll_interval=30, timeout=1800)
    if "error" in result:
        print(f"  Order failed or timed out: {result}")
        return None

    order_data = result.get("order", result)
    scraped = order_data.get("scraped", 0)
    print(f"  Scraping complete: {scraped} profiles scraped")

    # 5. Generate and download export
    print(f"\n[5/6] Generating {export_format} export...")
    exports = order_data.get("exports", {})
    file_url = None

    # Check if export is already available
    export_info = exports.get(export_format, {})
    if export_info and export_info.get("status") == "completed" and export_info.get("file_url"):
        file_url = export_info["file_url"]
    else:
        # Trigger export generation
        export_result = generate_export(order_id, export_format)
        if "error" in export_result:
            print(f"  Export failed: {export_result}")
            return None

        # Poll for export completion
        for _ in range(60):
            time.sleep(5)
            order_check = get_order(order_id)
            if "error" in order_check:
                continue
            o = order_check.get("order", order_check)
            ex = o.get("exports", {}).get(export_format, {})
            if ex.get("status") == "completed" and ex.get("file_url"):
                file_url = ex["file_url"]
                break
            print(f"  Export status: {ex.get('status', 'unknown')}...")

    if not file_url:
        print("  Could not get export file URL")
        return None

    safe_name = order_name.replace(" ", "_").lower()
    csv_path = os.path.join(output_dir, f"linkedin_leads_{safe_name}.csv")
    download_export(file_url, csv_path)

    # 6. Parse and summarize
    print(f"\n[6/6] Parsing leads...")
    leads = parse_export_csv(csv_path)
    print(f"  Loaded {len(leads)} leads from export")

    emails_found = sum(1 for l in leads if l.get("email"))
    print(f"  Leads with email: {emails_found}/{len(leads)}")

    return csv_path


def parse_export_csv(csv_path):
    """Read the Vayne export CSV and return list of dicts."""
    leads = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            leads.append(dict(row))
    return leads


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Scrape leads from LinkedIn Sales Navigator")
    parser.add_argument("--url", required=True, help="Sales Navigator search URL")
    parser.add_argument("--name", default=None, help="Order name (default: auto-generated)")
    parser.add_argument("--limit", type=int, default=None, help="Max leads to scrape")
    parser.add_argument("--enrich-emails", action="store_true", help="Enable Vayne email enrichment")
    parser.add_argument("--export-format", default="advanced", choices=["simple", "advanced"],
                        help="Export format (default: advanced)")
    parser.add_argument("--output-dir", default=None, help="Output directory (default: outreach/)")
    args = parser.parse_args()

    result = scrape_leads(
        url=args.url,
        name=args.name,
        limit=args.limit,
        enrich_emails=args.enrich_emails,
        export_format=args.export_format,
        output_dir=args.output_dir
    )

    if result:
        print(f"\nDone! Output: {result}")
    else:
        print("\nFailed to scrape leads")
        sys.exit(1)

#!/usr/bin/env python3
"""
LinkedIn posts scraper — scrapes recent posts for a list of LinkedIn profiles
using Apify actor harvestapi/linkedin-profile-posts (no cookies needed, $2/1k).

Usage:
    python3 linkedin_scrape_posts.py --input linkedin_leads_target.csv --posts-per-profile 3
    python3 linkedin_scrape_posts.py --input linkedin_leads_target.csv --output posts.json
"""

import os
import sys
import csv
import json
import argparse
from apify_client import ApifyClient
from dotenv import load_dotenv

load_dotenv("workflows/.env")

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

APIFY_TOKEN = os.getenv("APIFY_API_TOKEN")
BASE_DIR = "outreach"
POST_ACTOR = "harvestapi/linkedin-profile-posts"


def load_linkedin_urls(csv_path):
    """Load LinkedIn profile URLs from a CSV file.
    Tries common column names for LinkedIn URLs."""
    urls = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        columns = reader.fieldnames or []

        # Find the LinkedIn URL column
        url_col = None
        for candidate in ["linkedin_url", "linkedinUrl", "LinkedIn URL",
                          "linkedin_profile_url", "profile_url", "LinkedIn Profile URL",
                          "linkedInUrl", "Linkedin URL"]:
            if candidate in columns:
                url_col = candidate
                break

        if not url_col:
            # Try partial match
            for col in columns:
                if "linkedin" in col.lower() and "url" in col.lower():
                    url_col = col
                    break

        if not url_col:
            print(f"  Could not find LinkedIn URL column. Available columns: {columns}")
            return []

        print(f"  Using column: '{url_col}'")
        for row in reader:
            url = row.get(url_col, "").strip()
            if url and "linkedin.com/in/" in url:
                urls.append(url)

    return urls


def scrape_posts(linkedin_urls, posts_per_profile=3):
    """Scrape recent posts for a list of LinkedIn profile URLs via Apify."""
    client = ApifyClient(APIFY_TOKEN)
    all_posts = {}

    print(f"\nScraping posts for {len(linkedin_urls)} profiles ({posts_per_profile} posts each)...")
    print(f"  Actor: {POST_ACTOR}")
    print(f"  Estimated cost: ~${len(linkedin_urls) * posts_per_profile * 0.002:.2f}")

    # Batch profiles to avoid massive single runs
    batch_size = 50
    total_batches = (len(linkedin_urls) + batch_size - 1) // batch_size

    for batch_num in range(total_batches):
        start = batch_num * batch_size
        end = min(start + batch_size, len(linkedin_urls))
        batch_urls = linkedin_urls[start:end]
        print(f"\n  Batch {batch_num + 1}/{total_batches} ({len(batch_urls)} profiles)...")

        run_input = {
            "profileUrls": batch_urls,
            "maxPosts": posts_per_profile,
        }

        try:
            run = client.actor(POST_ACTOR).call(run_input=run_input)
            items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
            print(f"  Got {len(items)} post results")

            for item in items:
                # Profile URL is in query.profilePublicIdentifier
                query = item.get("query", {})
                profile_url = query.get("profilePublicIdentifier", "")
                if not profile_url:
                    # Fallback: try author linkedinUrl
                    author = item.get("author", {})
                    profile_url = author.get("linkedinUrl", "")
                if not profile_url:
                    continue

                profile_key = normalize_linkedin_url(profile_url)

                if profile_key not in all_posts:
                    all_posts[profile_key] = []

                # Extract engagement metrics (nested under "engagement")
                engagement = item.get("engagement", {})
                posted_at = item.get("postedAt", {})

                post_data = {
                    "text": item.get("content", ""),
                    "date": posted_at.get("date", posted_at.get("postedAgoText", "")),
                    "reactions": engagement.get("likes", 0),
                    "comments": engagement.get("comments", 0),
                    "reposts": engagement.get("shares", 0),
                    "post_url": item.get("linkedinUrl", ""),
                    "author_name": item.get("author", {}).get("name", ""),
                }

                # Only keep posts with actual text content
                if post_data["text"] and len(post_data["text"].strip()) > 20:
                    all_posts[profile_key].append(post_data)

        except Exception as e:
            print(f"  Error in batch {batch_num + 1}: {str(e)[:200]}")
            continue

    # Also map original URLs to normalized keys
    profiles_with_posts = sum(1 for v in all_posts.values() if v)
    total_posts = sum(len(v) for v in all_posts.values())
    print(f"\n  Profiles with posts: {profiles_with_posts}/{len(linkedin_urls)}")
    print(f"  Total posts scraped: {total_posts}")

    return all_posts


def normalize_linkedin_url(url):
    """Normalize LinkedIn URL for consistent matching."""
    url = url.strip().rstrip("/").lower()
    # Remove query params
    if "?" in url:
        url = url.split("?")[0]
    # Ensure consistent format
    if not url.startswith("http"):
        url = f"https://www.linkedin.com/in/{url}"
    return url


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Scrape recent LinkedIn posts for profiles")
    parser.add_argument("--input", required=True, help="Input CSV with linkedin_url column")
    parser.add_argument("--output", default=None, help="Output JSON path (default: auto-generated)")
    parser.add_argument("--posts-per-profile", type=int, default=3, help="Posts to scrape per profile (default: 3)")
    parser.add_argument("--limit", type=int, default=None, help="Max profiles to process (for testing)")
    args = parser.parse_args()

    # Load URLs
    urls = load_linkedin_urls(args.input)
    if not urls:
        print("No LinkedIn URLs found in input file")
        sys.exit(1)

    if args.limit:
        urls = urls[:args.limit]
        print(f"  Limited to {args.limit} profiles (testing mode)")

    print(f"Loaded {len(urls)} LinkedIn profile URLs")

    # Scrape posts
    posts = scrape_posts(urls, posts_per_profile=args.posts_per_profile)

    # Save output
    output_path = args.output
    if not output_path:
        input_name = os.path.splitext(os.path.basename(args.input))[0]
        output_path = os.path.join(BASE_DIR, f"linkedin_posts_{input_name}.json")

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(posts, f, indent=2, ensure_ascii=False)

    print(f"\nDone! Output: {output_path}")

#!/usr/bin/env python3
"""
LinkedIn connection note generator — uses Claude Sonnet to create personalized
connection request notes based on a lead's recent LinkedIn posts.

Usage:
    python3 linkedin_generate_notes.py --leads linkedin_leads_target.csv --posts linkedin_posts_target.json
    python3 linkedin_generate_notes.py --leads leads.csv --posts posts.json --output final.csv
"""

import os
import sys
import csv
import json
import re
import time
import argparse
import anthropic
from dotenv import load_dotenv

load_dotenv("workflows/.env")

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
BASE_DIR = "outreach"

NOTE_PROMPT = """You are writing a LinkedIn connection request note. It must feel like a real human wrote it - casual, genuine, not salesy.

RULES:
- MUST be under 200 characters total
- Casual, human tone
- Reference their recent post/activity naturally
- If the post is an achievement announcement, lead with congratulations
- NEVER start with "I noticed", "I came across", "I saw your post about"
- NEVER say "saw your new post about [topic]" - that pattern feels AI-generated
- No em dashes (use regular dashes if needed)
- No exclamation marks overload (max 1)
- If there's genuinely nothing relevant to reference, respond with exactly: SKIP
- Keep it natural - write like you'd text a professional acquaintance

GOOD examples:
- "Hey John, love your new website, looks great!! I've been following you for a while, as I'm building my career in recruitment now, would love to connect!"
- "congrats on the Series B, that's huge! been following your journey for a while, would love to connect"
- "your take on AI in recruiting was spot on - building something similar myself, would love to connect"

BAD examples (NEVER do this):
- "I noticed your recent post about AI trends..." (AI pattern)
- "I came across your profile and was impressed..." (AI pattern)
- "Saw your new post about publishing a new website" (robotic)
- "I'd love to connect and explore synergies" (corporate)

LEAD INFO:
First name: {first_name}
Title: {title}
Company: {company}

RECENT POSTS:
{posts_text}

Write ONE connection note. Output ONLY the note text (or SKIP if nothing relevant). No quotes, no explanation."""


def load_leads(csv_path):
    """Load leads from CSV."""
    leads = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            leads.append(dict(row))
    return leads


def load_posts(json_path):
    """Load posts JSON mapping."""
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


def normalize_linkedin_url(url):
    """Normalize for matching against posts dict."""
    url = url.strip().rstrip("/").lower()
    if "?" in url:
        url = url.split("?")[0]
    return url


def find_linkedin_url_column(columns):
    """Find the LinkedIn URL column from available columns."""
    for candidate in ["linkedin_url", "linkedinUrl", "LinkedIn URL",
                      "linkedin_profile_url", "profile_url",
                      "LinkedIn Profile URL", "linkedInUrl", "Linkedin URL"]:
        if candidate in columns:
            return candidate
    for col in columns:
        if "linkedin" in col.lower() and "url" in col.lower():
            return col
    return None


def find_name_column(columns):
    """Find the first name column."""
    for candidate in ["first_name", "first name", "firstName", "First Name"]:
        if candidate in columns:
            return candidate
    return None


def find_title_column(columns):
    """Find the title/headline column."""
    for candidate in ["title", "job title", "headline", "Title", "Headline",
                      "job_title", "position", "Position", "Job Title"]:
        if candidate in columns:
            return candidate
    return None


def find_company_column(columns):
    """Find the company column."""
    for candidate in ["company_name", "company", "companyName", "Company",
                      "Company Name", "current_company"]:
        if candidate in columns:
            return candidate
    return None


def generate_note(lead, posts, client, retry_count=0):
    """Generate a single connection note for a lead."""
    first_name = lead.get("first_name", lead.get("firstName", ""))
    title = lead.get("title", lead.get("headline", ""))
    company = lead.get("company_name", lead.get("companyName", lead.get("company", "")))

    if not posts:
        return ""

    # Format posts for the prompt
    posts_text = ""
    for i, post in enumerate(posts[:3], 1):
        text = post.get("text", "")[:500]
        reactions = post.get("reactions", 0)
        date = post.get("date", "")
        posts_text += f"\nPost {i} ({date}, {reactions} reactions):\n{text}\n"

    if not posts_text.strip():
        return ""

    prompt = NOTE_PROMPT.format(
        first_name=first_name,
        title=title,
        company=company,
        posts_text=posts_text
    )

    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}]
        )

        note = response.content[0].text.strip()

        # Check for SKIP
        if note.upper() == "SKIP" or note.upper().startswith("SKIP"):
            return ""

        # Remove quotes if wrapped
        if (note.startswith('"') and note.endswith('"')) or \
           (note.startswith("'") and note.endswith("'")):
            note = note[1:-1]

        # Validate length
        if len(note) > 200:
            # Try to truncate naturally
            if "," in note[:190]:
                note = note[:note.rindex(",", 0, 190)]
            else:
                note = note[:197] + "..."

        # Quality checks
        bad_starts = ["i noticed", "i came across", "i saw your", "saw your new post about"]
        for bad in bad_starts:
            if note.lower().startswith(bad):
                return ""

        # Check for em dashes
        note = note.replace("—", "-").replace("–", "-")

        return note

    except anthropic.RateLimitError:
        if retry_count < 3:
            wait = (2 ** retry_count) * 2
            time.sleep(wait)
            return generate_note(lead, posts, client, retry_count + 1)
        return ""

    except Exception as e:
        print(f"  Error generating note: {str(e)[:100]}")
        return ""


def generate_notes(leads_csv, posts_json, output_path=None):
    """Generate connection notes for all leads that have posts."""

    leads = load_leads(leads_csv)
    posts_data = load_posts(posts_json)
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    columns = list(leads[0].keys()) if leads else []
    url_col = find_linkedin_url_column(columns)
    name_col = find_name_column(columns)
    title_col = find_title_column(columns)
    company_col = find_company_column(columns)

    print(f"Loaded {len(leads)} leads, {len(posts_data)} profiles with posts")
    print(f"  URL column: {url_col}")
    print(f"  Name column: {name_col}")

    if not url_col:
        print("  ERROR: No LinkedIn URL column found")
        return None

    # Match leads to posts and generate notes
    generated = 0
    skipped = 0
    no_posts = 0

    for i, lead in enumerate(leads):
        linkedin_url = lead.get(url_col, "")
        normalized = normalize_linkedin_url(linkedin_url)

        # Try to find posts for this profile
        profile_posts = posts_data.get(normalized, [])

        # Try alternate URL formats if not found
        if not profile_posts:
            for key in posts_data:
                if normalized in key or key in normalized:
                    profile_posts = posts_data[key]
                    break

        if not profile_posts:
            lead["connection_note"] = ""
            no_posts += 1
            continue

        # Remap fields for the generator
        lead_info = {
            "first_name": lead.get(name_col, "") if name_col else "",
            "title": lead.get(title_col, "") if title_col else "",
            "company_name": lead.get(company_col, "") if company_col else "",
        }

        note = generate_note(lead_info, profile_posts, client)

        if note:
            lead["connection_note"] = note
            generated += 1
            print(f"  [{i+1}/{len(leads)}] {lead_info['first_name']}: {note[:80]}...")
        else:
            lead["connection_note"] = ""
            skipped += 1

        # Brief pause between API calls
        time.sleep(0.5)

    print(f"\nResults: {generated} notes generated, {skipped} skipped (no good content), {no_posts} no posts")

    # Write output CSV
    if not output_path:
        input_name = os.path.splitext(os.path.basename(leads_csv))[0]
        output_path = os.path.join(BASE_DIR, f"{input_name}_with_notes.csv")

    fieldnames = list(leads[0].keys()) if leads else []
    if "connection_note" not in fieldnames:
        fieldnames.append("connection_note")

    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(leads)

    return output_path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate personalized LinkedIn connection notes")
    parser.add_argument("--leads", required=True, help="Input CSV with leads")
    parser.add_argument("--posts", required=True, help="Input JSON with posts per profile")
    parser.add_argument("--output", default=None, help="Output CSV path (default: auto-generated)")
    args = parser.parse_args()

    result = generate_notes(args.leads, args.posts, args.output)

    if result:
        print(f"\nDone! Output: {result}")
    else:
        print("\nFailed to generate notes")
        sys.exit(1)

---
name: linkedin-outreach
description: Scrape leads from LinkedIn Sales Navigator via Vayne.io, scrape their recent posts via Apify, and generate personalized connection request notes with Claude. Use when the user wants to run LinkedIn outreach, scrape Sales Nav, or generate connection notes.
argument-hint: <sales-nav-url> [--limit N]
---

# LinkedIn Outreach Pipeline

Scrape leads from LinkedIn Sales Navigator, grab their recent posts, and generate personalized connection request notes - all automated.

## Flow

```
Sales Nav URL --> Vayne.io (scrape leads) --> Apify (scrape posts) --> Claude Haiku (generate notes) --> CSV output
```

## Scripts

All scripts are in `$SKILL_DIR/scripts/`:

| Script | Purpose |
|--------|---------|
| `vayne_client.py` | Vayne.io API client (credits, orders, scraping) |
| `linkedin_scrape_leads.py` | Scrape leads from Sales Nav URL via Vayne |
| `linkedin_scrape_posts.py` | Scrape recent LinkedIn posts via Apify |
| `linkedin_generate_notes.py` | Generate personalized connection notes via Claude Haiku |

## Step-by-Step Process

### Step 1: Scrape Leads from Sales Navigator

```bash
SKILL_DIR=~/.claude/skills/linkedin-outreach

# Check credits first
python3 $SKILL_DIR/scripts/vayne_client.py credits

# Check how many leads match the URL
python3 $SKILL_DIR/scripts/vayne_client.py check-url "<SALES_NAV_URL>"

# Scrape leads
python3 $SKILL_DIR/scripts/linkedin_scrape_leads.py \
  --url "<SALES_NAV_URL>" \
  --name "Target Niche Name" \
  --limit 100 \
  --export-format advanced
```

Output: `linkedin_leads_{name}.csv` in your current directory.

### Step 2: Scrape Recent Posts

```bash
python3 $SKILL_DIR/scripts/linkedin_scrape_posts.py \
  --input linkedin_leads_{name}.csv \
  --posts-per-profile 3
```

Output: `linkedin_posts_{name}.json` in your current directory.

### Step 3: Generate Connection Notes

```bash
python3 $SKILL_DIR/scripts/linkedin_generate_notes.py \
  --leads linkedin_leads_{name}.csv \
  --posts linkedin_posts_{name}.json
```

Output: `{name}_with_notes.csv` - original lead data + `connection_note` column. Upload this to LinkedIn Helper.

## Connection Note Rules

- Under 200 characters
- Casual, human tone - no corporate speak
- Reference their recent post/activity naturally
- Achievement posts: "congrats on [thing], been following you for a while..."
- NEVER: "I noticed...", "I came across...", "saw your new post about..."
- No em dashes
- If no relevant activity: note is left blank (skip that lead)

## Vayne API Quick Reference

```bash
SKILL_DIR=~/.claude/skills/linkedin-outreach

python3 $SKILL_DIR/scripts/vayne_client.py credits        # Check credits
python3 $SKILL_DIR/scripts/vayne_client.py auth-status    # Check LinkedIn cookie
python3 $SKILL_DIR/scripts/vayne_client.py check-url "<URL>"  # Validate URL (free)
python3 $SKILL_DIR/scripts/vayne_client.py list-orders    # List recent orders
python3 $SKILL_DIR/scripts/vayne_client.py get-order <ID> # Check order status
```

## API Keys Required

Set these as environment variables or in a `.env` file in your working directory:

```
VAYNE_API_KEY=your-vayne-api-key
APIFY_API_TOKEN=your-apify-token
ANTHROPIC_API_KEY=sk-ant-...
```

## Costs

| Resource | Cost |
|----------|------|
| Vayne lead scraping | ~1 credit per lead |
| Vayne email enrichment | 1 enrichment credit per email |
| Apify post scraping | ~$2 per 1,000 posts |
| Claude Haiku (note generation) | ~$0.0003 per note |

## Troubleshooting

- **LinkedIn auth expired**: Run `vayne_client.py auth-status`. Update cookie in Vayne dashboard.
- **Insufficient credits**: Check with `vayne_client.py credits`. Purchase more in Vayne dashboard.
- **No posts found**: Some profiles have no public posts. The note generator skips them automatically.
- **Rate limited**: Scripts have built-in retry with backoff. Wait a few minutes if it persists.

# FinIQ Signal Tracker

Primary research tool for Team QWERTY's whitepaper for the FinIQ Consulting Case Competition 2026 (IIM Ahmedabad): *Scaling Expertise, Not Headcount*.

Live page: https://yash17082002.github.io/Data-Scraping-FinIQ/

## What it does

1. **Collects** public items every day through GitHub Actions: Google News searches, the GDELT news database, Finextra, Economic Times, Business Standard and BusinessLine feeds, Reddit, Hacker News, and the newsroom and careers pages of FinIQ and Leonteq.
2. **Removes duplicates** by URL and keeps 120 days of history.
3. **Tags** each item against the paper's ten hypotheses (`scraper/hypotheses.json`) and five regions, using keyword lists.
4. **Publishes** `data/items.json`, `data/summary.json` and a run log (`data/runs.json`) to the website.

Keyword tags flag items for reading. They are not evidence on their own: the team reads every item before citing it.

## Run locally

```bash
pip install -r scraper/requirements.txt
python scraper/scrape.py
python -m http.server 8000   # then open http://localhost:8000
```

## Files

- `scraper/scrape.py` - collection, tagging and summaries
- `scraper/sources.json` - search terms, feeds and pages
- `scraper/hypotheses.json` - the ten hypotheses and their keywords
- `.github/workflows/scrape.yml` - daily schedule (06:47 IST)
- `index.html` - the dashboard

Only public pages and official feeds are used. Each source fails on its own without stopping the run.

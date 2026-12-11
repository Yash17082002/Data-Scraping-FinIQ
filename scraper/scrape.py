"""FinIQ signal tracker.

Collects public news, forum posts and company-page updates that bear on the
whitepaper's ten hypotheses, tags each item, and writes JSON for the website.

Runs daily on GitHub Actions. Each source is optional: if one fails, the run
logs the error and carries on with the rest.
"""
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus

import feedparser
import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "scraper" / "sources.json").read_text())
HYP = json.loads((ROOT / "scraper" / "hypotheses.json").read_text())
DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
UA = {"User-Agent": "finiq-signal-tracker/1.0 (academic research; IIM Ahmedabad case competition)"}
NOW = datetime.now(timezone.utc)
KEEP_DAYS = 120
log = []


def note(source, ok, n=0, err=""):
    log.append({"source": source, "ok": ok, "items": n, "error": err[:200]})
    print(f"[{'ok' if ok else 'fail'}] {source}: {n} {err[:120]}", file=sys.stderr)


def get(url, **kw):
    r = requests.get(url, headers=UA, timeout=25, **kw)
    r.raise_for_status()
    return r


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(entry):
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    return NOW


def item(source, kind, title, url, when, summary="", tags=None):
    if when > NOW + timedelta(days=1):   # some feeds carry wrong future dates
        when = NOW
    title = re.sub(r"\s+", " ", (title or "")).strip()
    summary = re.sub(r"<[^>]+>", " ", summary or "")
    summary = re.sub(r"\s+", " ", summary).strip()[:400]
    return {"id": hashlib.sha1((url or title).encode()).hexdigest()[:16], "source": source, "kind": kind,
            "title": title, "url": url, "date": iso(when), "summary": summary, "query_tags": tags or []}


# ---------- sources ----------
def google_news():
    out = []
    for q in CFG["queries"]:
        url = f"https://news.google.com/rss/search?q={quote_plus(q['q'])}+when:90d&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            feed = feedparser.parse(get(url).content)
            for e in feed.entries[:25]:
                out.append(item("Google News", "news", e.get("title"), e.get("link"), parse_time(e), e.get("summary", ""), q["tags"]))
            note(f"Google News: {q['q']}", True, len(feed.entries[:25]))
        except Exception as ex:
            note(f"Google News: {q['q']}", False, err=str(ex))
        time.sleep(1)
    return out


def gdelt():
    out = []
    for q in CFG["queries"][:8]:
        url = ("https://api.gdeltproject.org/api/v2/doc/doc?mode=artlist&format=json&maxrecords=50&timespan=3months&query="
               + quote_plus(q["q"].replace('"', "")))
        try:
            arts = None
            for attempt in range(3):
                r = requests.get(url, headers=UA, timeout=30)
                if r.status_code == 429:
                    time.sleep(20 * (attempt + 1)); continue
                r.raise_for_status(); arts = r.json().get("articles", []); break
            if arts is None:
                raise RuntimeError("GDELT rate limit after 3 tries")
            for a in arts:
                when = datetime.strptime(a.get("seendate", "")[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc) if a.get("seendate") else NOW
                out.append(item("GDELT", "news", a.get("title"), a.get("url"), when, a.get("domain", ""), q["tags"]))
            note(f"GDELT: {q['q']}", True, len(arts))
        except Exception as ex:
            note(f"GDELT: {q['q']}", False, err=str(ex))
        time.sleep(12)  # GDELT asks for one request every five seconds; shared runners need more
    return out


def rss_feeds():
    out = []
    for f in CFG["rss"]:
        try:
            feed = feedparser.parse(get(f["url"]).content)
            for e in feed.entries[:60]:
                out.append(item(f["name"], "news", e.get("title"), e.get("link"), parse_time(e), e.get("summary", "")))
            note(f["name"], True, len(feed.entries[:60]))
        except Exception as ex:
            note(f["name"], False, err=str(ex))
    return out


def reddit():
    out = []
    for sub in CFG["subreddits"]:
        url = f"https://www.reddit.com/r/{sub}/new/.rss?limit=50"
        try:
            feed = feedparser.parse(get(url).content)
            posts = feed.entries[:50]
            for e in posts:
                out.append(item(f"Reddit r/{sub}", "forum", e.get("title"), e.get("link"), parse_time(e), e.get("summary", "")))
            note(f"Reddit r/{sub}", True, len(posts))
        except Exception as ex:
            note(f"Reddit r/{sub}", False, err=str(ex))
        time.sleep(2)
    return out


def hacker_news():
    out = []
    for q in ["fintech", "structured products", "low-code", "AI coding assistant bank", "wealth management software"]:
        url = f"https://hn.algolia.com/api/v1/search_by_date?tags=story&hitsPerPage=30&query={quote_plus(q)}"
        try:
            hits = get(url).json().get("hits", [])
            for h in hits:
                out.append(item("Hacker News", "forum", h.get("title"), h.get("url") or f"https://news.ycombinator.com/item?id={h.get('objectID')}",
                                datetime.fromtimestamp(h.get("created_at_i", time.time()), tz=timezone.utc)))
            note(f"Hacker News: {q}", True, len(hits))
        except Exception as ex:
            note(f"Hacker News: {q}", False, err=str(ex))
    return out


def company_pages():
    out, jobs = [], {}
    for pg in CFG["pages"]:
        try:
            soup = BeautifulSoup(get(pg["url"]).text, "html.parser")
            text = soup.get_text(" ", strip=True)
            if pg["kind"] == "jobs":
                low = text.lower()
                jobs[pg["name"]] = {k: low.count(k) for k in
                                    ["business analyst", "developer", "product owner", "project manager", "london", "singapore", "dubai", "zurich", "pune"]}
            n = 0
            for a in soup.find_all("a"):
                t = a.get_text(" ", strip=True)
                href = a.get("href") or ""
                if 25 <= len(t) <= 180 and href and not href.startswith("#"):
                    url = requests.compat.urljoin(pg["url"], href)
                    out.append(item(pg["name"], pg["kind"], t, url, NOW))
                    n += 1
                    if n >= 40:
                        break
            note(pg["name"], True, n)
        except Exception as ex:
            note(pg["name"], False, err=str(ex))
    return out, jobs


# ---------- tagging ----------
REGIONS = {"Europe": ["europe", "switzerland", "swiss", "spain", "france", "germany", "london", "uk ", "zurich", "liechtenstein"],
           "Asia": ["singapore", "hong kong", "malaysia", "japan", "china", "asia"],
           "India": ["india", "pune", "mumbai", "bengaluru", "bangalore", "nashik"],
           "GCC": ["uae", "dubai", "abu dhabi", "saudi", "gcc", "qatar"],
           "Americas": ["united states", "u.s.", "us ", "canada", "new york"]}


DOMAIN = ["structured product", "structured note", "wealth", "private bank", "fintech", "banking software", "capital markets",
          "investment platform", "multi-issuer", "issuer", "derivative", "certificate", "asset manag", "broker", "low-code", "low code",
          "copilot", "coding assistant", "finiq", "leonteq", "luma", "icapital", "contineo", "temenos", "intellect design", "avaloq", "murex"]


def tag(it):
    text = f" {it['title']} {it['summary']} ".lower()
    it["on_topic"] = any(d in text for d in DOMAIN) or "company" in it.get("query_tags", []) or "competitor" in it.get("query_tags", [])
    it["hypotheses"] = [h for h, v in HYP.items() if any(t in text for t in v["terms"])] if it["on_topic"] else []
    it["regions"] = [r for r, words in REGIONS.items() if any(w in text for w in words)]
    return it


def main():
    old = []
    f = DATA / "items.json"
    if f.exists():
        old = json.loads(f.read_text())
    new = []
    new += google_news()
    new += gdelt()
    new += rss_feeds()
    new += reddit()
    new += hacker_news()
    pages, jobs = company_pages()
    new += pages

    seen, merged = set(), []
    for it in [tag(x) for x in new] + [tag(x) for x in old]:
        if not it.get("title") or it["id"] in seen:
            continue
        seen.add(it["id"])
        merged.append(it)
    cutoff = iso(NOW - timedelta(days=KEEP_DAYS))
    for m in merged:
        if m["date"] > iso(NOW + timedelta(days=1)):
            m["date"] = iso(NOW)
    merged = [m for m in merged if m["date"] >= cutoff or m["kind"] == "jobs"]
    merged.sort(key=lambda m: m["date"], reverse=True)
    relevant = [m for m in merged if m["hypotheses"]]

    by_h = {h: sum(h in m["hypotheses"] for m in relevant) for h in HYP}
    by_src = {}
    for m in merged:
        by_src[m["source"]] = by_src.get(m["source"], 0) + 1
    by_week = {}
    for m in relevant:
        wk = datetime.strptime(m["date"][:10], "%Y-%m-%d").strftime("%G-W%V")
        by_week[wk] = by_week.get(wk, 0) + 1
    by_region = {r: sum(r in m["regions"] for m in relevant) for r in REGIONS}
    matrix = {h: {r: sum(h in m["hypotheses"] and r in m["regions"] for m in relevant) for r in REGIONS} for h in HYP}

    summary = {"updated": iso(NOW), "total_items": len(merged), "tagged_items": len(relevant), "by_hypothesis": by_h,
               "hypothesis_labels": {h: v["label"] for h, v in HYP.items()}, "by_source": by_src,
               "by_week": dict(sorted(by_week.items())), "by_region": by_region, "matrix": matrix, "jobs": jobs}
    f.write_text(json.dumps(merged[:4000], indent=0))
    (DATA / "summary.json").write_text(json.dumps(summary, indent=1))
    runs = json.loads((DATA / "runs.json").read_text()) if (DATA / "runs.json").exists() else []
    runs = ([{"time": iso(NOW), "sources": log, "new_items": len(new)}] + runs)[:30]
    (DATA / "runs.json").write_text(json.dumps(runs, indent=1))
    print(f"done: {len(merged)} items, {len(relevant)} tagged", file=sys.stderr)


if __name__ == "__main__":
    main()

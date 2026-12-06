#!/usr/bin/env python3
"""Fetch feeds.txt, rank fresh news, and post at most one WhatsApp Status per run."""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import email.utils
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, urlencode, urlparse, urlunparse

import feedparser
import requests

WAHA_URL = os.getenv("WAHA_URL", "https://waha-quyx.onrender.com").rstrip("/")
WAHA_SESSION = os.getenv("WAHA_SESSION", "default")
FEEDS_URL = os.getenv("FEEDS_URL", "https://raw.githubusercontent.com/oaksoye09/waha/core/feeds.txt")
RSSHUB_URL = os.getenv("RSSHUB_URL", "https://rsshub.app").rstrip("/")
USER_AGENT = "WahaNewsStatusBot/1.0"
VIRAL_WORDS = ("viral", "trend", "gündem oldu", "gündem yarattı", "izlenme rekoru", "rekor kırdı", "çok konuşuldu", "sosyal medyada", "paylaşım rekoru")
FUNNY_WORDS = ("komik", "güldüren", "kahkaha", "gülümseten", "mizah", "şaka", "eğlenceli", "ilginç görüntü")
# Importance of a story by its wording; the bot posts the most important story first
IMPORTANCE_WORDS = {
    "son dakika": 60, "flaş": 50, "acil": 30, "sıcak gelişme": 40, "resmen açıklandı": 25,
    "deprem": 45, "patlama": 45, "saldırı": 45, "terör": 45, "savaş": 40, "füze": 35, "şehit": 50,
    "hayatını kaybetti": 40, "öldü": 35, "ölü": 35, "yaralı": 25, "yangın": 30, "sel": 25, "kaza": 20,
    "gözaltı": 25, "tutuklandı": 25, "operasyon": 20, "istifa": 35, "görevden alındı": 30,
    "cumhurbaşkanı": 20, "erdoğan": 20, "bakan": 15, "meclis": 15, "seçim": 25,
    "faiz": 25, "merkez bankası": 25, "asgari ücret": 35, "zam": 25, "emekli": 20, "enflasyon": 25,
}
VIDEO_WORDS = ("video", "videolu", "görüntü", "izle", "kamera", "son dakika görüntü")
TRACKING_KEYS = {"fbclid", "gclid", "ref", "ref_src", "s", "si", "source", "utm_campaign", "utm_medium", "utm_source", "utm_term"}

@dataclass
class Story:
    title: str
    link: str
    source: str
    published: dt.datetime | None
    summary: str
    video_url: str | None
    score: int


def log(message: str) -> None:
    print(f"[news-status] {message}", flush=True)


def canonical_url(value: str) -> str:
    p = urlparse(value.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in TRACKING_KEYS]
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", urlencode(query), ""))


def get_feed_urls() -> list[str]:
    response = requests.get(FEEDS_URL, headers={"User-Agent": USER_AGENT}, timeout=25)
    response.raise_for_status()
    urls = [line.strip() for line in response.text.splitlines() if line.strip().startswith(("https://", "http://")) and not line.lstrip().startswith("#")]
    return list(dict.fromkeys(urls))


def resolve_source(url: str) -> tuple[str, str]:
    p = urlparse(url)
    if p.hostname and p.hostname.lower() in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}:
        handle = p.path.strip("/").split("/")[0]
        if handle and handle.lower() not in {"home", "explore", "search", "i"}:
            # The Oracle RSSHub is private: RSSHUB_KEY is its ACCESS_KEY
            key = os.getenv("RSSHUB_KEY", "")
            query = f"?key={quote(key)}" if key else ""
            return f"{RSSHUB_URL}/twitter/user/{handle}{query}", handle
    return url, (p.hostname or "feed").removeprefix("www.")


def parse_published(entry: dict) -> dt.datetime | None:
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return dt.datetime(*value[:6], tzinfo=dt.timezone.utc)
            except (TypeError, ValueError, OverflowError):
                pass
    for key in ("published", "updated", "created"):
        value = entry.get(key)
        if value:
            try:
                parsed = email.utils.parsedate_to_datetime(value)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt.timezone.utc)
                return parsed.astimezone(dt.timezone.utc)
            except (TypeError, ValueError, OverflowError):
                pass
    return None


def find_video(entry: dict) -> str | None:
    links = []
    for item in (entry.get("enclosures", []) or []) + (entry.get("media_content", []) or []) + (entry.get("links", []) or []):
        links.append((item.get("href") or item.get("url"), item.get("type", "")))
    for link, mime in links:
        if link and (str(mime).lower().startswith("video/") or urlparse(link).path.lower().endswith((".mp4", ".m4v"))):
            return link
    # RSSHub puts X (Twitter) videos inside the description HTML
    description = str(entry.get("summary", entry.get("description", "")))
    match = re.search(r"<(?:video|source)\b[^>]*\bsrc=[\"']([^\"']+)", description)
    if match:
        return html.unescape(match.group(1))
    return None


# Evergreen SEO pages ("deprem mi oldu?", "maç hangi kanalda?") that sites republish daily
CLICKBAIT_PATTERNS = re.compile(
    r"deprem mi oldu|az önce deprem|son depremler|nerede oldu|kaç şiddetinde"
    r"|ne zaman|saat kaçta|hangi kanalda|canlı izle|şifresiz izle|nasıl yapılır|kimdir|nedir|ne demek"
    r"|namaz vakti|ezan vakti|hava durumu|altın fiyatları|döviz kuru|dolar kuru|euro kuru|burç yorumları|bugün hangi gün"
    r"|tatil mi|okullar tatil|resmi tatil|kar tatili"
)


def is_clickbait(title: str) -> bool:
    folded = title.casefold()
    # Two or more questions in one title is the usual shape of these pages
    return bool(CLICKBAIT_PATTERNS.search(folded)) or folded.count("?") >= 2


def importance(text: str) -> int:
    # Short words must match whole ("zam" but not "zaman"); longer ones may take Turkish suffixes
    total = 0
    for word, weight in IMPORTANCE_WORDS.items():
        end = r"\b" if len(word) <= 4 else ""
        if re.search(rf"\b{re.escape(word)}{end}", text):
            total += weight
    return total


def make_story(entry: dict, source: str) -> Story | None:
    title = html.unescape(re.sub(r"<[^>]*>", " ", str(entry.get("title", "")))).strip()
    link = str(entry.get("link", "")).strip()
    if not title or not link:
        return None
    if is_clickbait(title):
        return None
    summary = html.unescape(re.sub(r"<[^>]*>", " ", str(entry.get("summary", entry.get("description", "")))))
    text = f"{title} {summary}".casefold()
    video = find_video(entry)
    score = 0
    if video:
        score += 120
    elif any(w in text for w in VIDEO_WORDS):
        score += 30
    score += importance(text)
    if any(w in text for w in FUNNY_WORDS):
        score += 80
    if any(w in text for w in VIRAL_WORDS):
        score += 65
    if urlparse(link).hostname and urlparse(link).hostname.endswith("x.com"):
        score += 10
    published = parse_published(entry)
    if published:
        age_h = max(0, (dt.datetime.now(dt.timezone.utc) - published).total_seconds() / 3600)
        if age_h > float(os.getenv("MAX_STORY_AGE_HOURS", "36")):
            return None
        score += max(0, 36 - int(age_h))
    else:
        score += 5
    return Story(title[:240], link, source, published, summary[:800], video, score)


def fetch_feed(feed_url: str) -> list[Story]:
    resolved, source = resolve_source(feed_url)
    try:
        response = requests.get(resolved, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"}, timeout=18)
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        if parsed.bozo and not parsed.entries:
            log(f"feed parse failed: {source}")
            return []
        results = []
        for entry in parsed.entries[:20]:
            story = make_story(entry, source)
            if story:
                results.append(story)
        return results
    except Exception as exc:
        log(f"feed unavailable: {source} ({type(exc).__name__})")
        return []


def headers() -> dict[str, str]:
    key = os.getenv("WAHA_API_KEY", "")
    if not key:
        raise RuntimeError("WAHA_API_KEY is not configured")
    return {"X-Api-Key": key, "Accept": "application/json", "Content-Type": "application/json"}


def ensure_session(session: str, h: dict[str, str]) -> None:
    response = requests.get(f"{WAHA_URL}/api/sessions/{session}", headers=h, timeout=20)
    response.raise_for_status()
    data = response.json()
    if data.get("status") != "WORKING":
        raise RuntimeError(f"WAHA session state is {data.get('status')}; expected WORKING")
    if (data.get("engine") or {}).get("engine") != "GOWS":
        raise RuntimeError("Configured WAHA session is not using GOWS")


def status_history(session: str, h: dict[str, str]) -> tuple[set[str], int | None]:
    """Return links already posted to Status and the time of the newest own post."""
    response = requests.get(f"{WAHA_URL}/api/{session}/chats/status%40broadcast/messages?limit=100&downloadMedia=false", headers=h, timeout=30)
    response.raise_for_status()
    data = response.json()
    messages = data if isinstance(data, list) else data.get("messages", [])
    seen = set()
    last_posted = None
    for item in messages:
        if item.get("fromMe"):
            body = item.get("body", "") or ""
            for link in re.findall(r"https?://[^\s<>]+", body):
                seen.add(canonical_url(link.rstrip(".,)")))
            timestamp = int(item.get("timestamp") or 0)
            if timestamp and (last_posted is None or timestamp > last_posted):
                last_posted = timestamp
    return seen, last_posted


def is_from_x(story: Story) -> bool:
    host = (urlparse(story.link).hostname or "").lower()
    return host in {"x.com", "www.x.com", "twitter.com", "www.twitter.com", "mobile.twitter.com"}


def is_priority(story: Story) -> bool:
    """Video, X (Twitter) and breaking ("son dakika") stories may skip the regular interval."""
    return story.video_url is not None or is_from_x(story) or "son dakika" in story.title.casefold()


def story_rank(story: Story) -> tuple:
    """Video stories first, then X posts, then other priority stories, then by score and recency."""
    published = story.published or dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return (story.video_url is not None, is_from_x(story), is_priority(story), story.score, published)


def too_soon(last_posted: int | None, env_name: str) -> bool:
    interval = float(os.getenv(env_name, "0"))
    if interval <= 0 or last_posted is None or os.getenv("IGNORE_POST_INTERVAL", "false").lower() == "true":
        return False
    # Runs start every 15 minutes and are often a few minutes late, so allow some slack
    slack = float(os.getenv("POST_INTERVAL_SLACK_MINUTES", "7"))
    elapsed = (time.time() - last_posted) / 60
    if elapsed < interval - slack:
        log(f"last post was {elapsed:.0f} min ago; {env_name}={interval:.0f}")
        return True
    return False


def excluded_recipients(session: str, h: dict[str, str]) -> list[str] | None:
    # Numbers may be separated by commas, semicolons or new lines
    blocked = {re.sub(r"\D", "", x) for x in re.split(r"[,;\n]+", os.getenv("WAHA_STATUS_BLOCKLIST", "")) if re.sub(r"\D", "", x)}
    if not blocked:
        return None
    contacts = []
    for offset in range(0, 10000, 100):
        r = requests.get(f"{WAHA_URL}/api/contacts/all?session={session}&limit=100&offset={offset}", headers=h, timeout=30)
        r.raise_for_status()
        page = r.json()
        contacts.extend(page)
        if len(page) < 100:
            break
    lids = {}
    for offset in range(0, 10000, 100):
        r = requests.get(f"{WAHA_URL}/api/{session}/lids?limit=100&offset={offset}", headers=h, timeout=30)
        r.raise_for_status()
        page = r.json()
        for row in page:
            if row.get("lid") and row.get("pn"):
                lids[row["lid"]] = row["pn"]
        if len(page) < 100:
            break
    recipients = []
    for contact in contacts:
        jid = contact.get("id", "")
        phone_jid = jid if jid.endswith("@c.us") else lids.get(jid, "")
        number = re.sub(r"\D", "", phone_jid.split("@", 1)[0])
        if number and number not in blocked:
            recipients.append(jid)
    me = requests.get(f"{WAHA_URL}/api/sessions/{session}/me", headers=h, timeout=20)
    me.raise_for_status()
    own = (me.json() or {}).get("id")
    if own and own not in recipients:
        recipients.insert(0, own)
    return recipients


def post_story(story: Story, session: str, h: dict[str, str], recipients: list[str] | None) -> None:
    caption = f"{story.title}\n{story.link}"
    if story.video_url:
        body = {"file": {"mimetype": "video/mp4", "url": story.video_url}, "caption": caption, "convert": True}
        if recipients is not None:
            body["contacts"] = recipients
        result = requests.post(f"{WAHA_URL}/api/{session}/status/video", headers=h, json=body, timeout=120)
        if result.ok:
            log(f"posted video status; score={story.score}; source={story.source}")
            return
        log(f"video status failed HTTP {result.status_code}; falling back to text")
    body = {"text": caption, "backgroundColor": "#202124", "font": 1}
    if recipients is not None:
        body["contacts"] = recipients
    result = requests.post(f"{WAHA_URL}/api/{session}/status/text", headers=h, json=body, timeout=60)
    result.raise_for_status()
    log(f"posted text status; score={story.score}; source={story.source}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--feeds-file", default=os.getenv("FEEDS_FILE", "feeds.txt"))
    args = parser.parse_args()
    session = os.getenv("WAHA_SESSION", "default")
    h = headers()
    if not args.dry_run:
        if os.getenv("WAHA_STATUS_ENABLED", "false").lower() != "true":
            log("publishing disabled; enable only after settings are reviewed")
            return 0
        ensure_session(session, h)
        posted, last_posted = status_history(session, h)
        # Even priority stories keep a minimum gap so Status does not flood
        if too_soon(last_posted, "PRIORITY_MIN_INTERVAL_MINUTES"):
            return 0
    feed_urls = get_feed_urls() if not args.feeds_file else None
    if args.feeds_file and os.path.exists(args.feeds_file):
        with open(args.feeds_file, encoding="utf-8") as file:
            feed_urls = [line.strip() for line in file if line.strip().startswith(("http://", "https://")) and not line.lstrip().startswith("#")]
    elif args.feeds_file and not os.path.exists(args.feeds_file):
        feed_urls = get_feed_urls()
    feed_urls = list(dict.fromkeys(feed_urls or []))
    log(f"loaded {len(feed_urls)} feed URLs")
    stories = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
        for batch in executor.map(fetch_feed, feed_urls):
            stories.extend(batch)
    unique = {canonical_url(story.link): story for story in stories}
    stories = list(unique.values())
    log(f"parsed {len(stories)} fresh stories")
    if args.dry_run:
        for story in sorted(stories, key=story_rank, reverse=True)[:15]:
            print(json.dumps({"score": story.score, "video": bool(story.video_url), "source": story.source, "title": story.title, "url": story.link}, ensure_ascii=False))
        return 0
    if not stories:
        log("no eligible news")
        return 0
    choices = [story for story in stories if canonical_url(story.link) not in posted]
    if not choices:
        log("all candidate links already appear in recent Status history")
        return 0
    choices.sort(key=story_rank, reverse=True)
    if not is_priority(choices[0]) and too_soon(last_posted, "MIN_POST_INTERVAL_MINUTES"):
        log("no priority story; waiting for the regular interval")
        return 0
    recipients = excluded_recipients(session, h)
    if recipients is not None and len(recipients) == 0:
        log("no recipients remain after blocklist")
        return 0
    post_story(choices[0], session, h, recipients)
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        log(f"run failed: {type(exc).__name__}: {exc}")
        raise SystemExit(1)

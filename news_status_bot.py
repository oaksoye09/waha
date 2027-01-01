#!/usr/bin/env python3
"""Fetch feeds.txt, rank fresh news, and post at most one WhatsApp Status per run."""
from __future__ import annotations

import argparse
import concurrent.futures
import threading
import calendar
import datetime as dt
import email.utils
import html
import json
import os
import random
import shutil
import subprocess
import tempfile
import base64
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import feedparser
import requests

WAHA_URL = os.getenv("WAHA_URL", "https://waha-quyx.onrender.com").rstrip("/")
WAHA_SESSION = os.getenv("WAHA_SESSION", "default")
FEEDS_URL = os.getenv("FEEDS_URL", "https://raw.githubusercontent.com/olcayaksoy01/waha/core/feeds.txt")
RSSHUB_URL = os.getenv("RSSHUB_URL", "https://rsshub.app").rstrip("/")
USER_AGENT = "WahaNewsStatusBot/1.0"
MAX_STATUS_VIDEO_SECONDS = 90
VIRAL_WORDS = ("viral", "trend", "gündem oldu", "gündem yarattı", "izlenme rekoru", "rekor kırdı", "çok konuşuldu", "sosyal medyada", "paylaşım rekoru", "ilgi gördü", "yoğun ilgi", "gündem yaratan")
FUNNY_WORDS = ("komik", "güldüren", "güldürdü", "kahkaha", "gülümseten", "gülmekten", "kırıp geçirdi", "mizah", "şaka", "eğlenceli", "ilginç görüntü")
VIDEO_WORDS = ("video", "videolu", "görüntü", "izle", "kamera", "son dakika görüntü")
URGENT_WORDS = ("cinayet", "öldü", "öldürüldü", "öldürülen", "ölü bulundu", "hayatını kaybetti", "hayatını kaybeden", "can verdi", "ölüm", "silahlı saldırı", "silahla vuruldu", "vurularak öldürüldü", "kurşunlandı", "ateş açıldı", "silah sesleri", "bıçaklandı", "şüpheli ölüm", "son dakika", "operasyon", "baskın", "gözaltına alındı", "yakalandı", "tutuklandı")
FUNNY_EMOJIS = set("😂🤣😅😆😹😜😝🤪🤭😄😁😛🤡")
# 2026-12-21 kullanici: "Hayvanli ve komik videolari one al." Hayvanli VIDEOLAR komik videolarla ayni ilk sirada.
# Kelime basi eslesir (Turkce ekler: "kedi" -> "kedisi", "köpe" -> "köpeği"); soyadi olabilenler (Aslan, Kaplan,
# Kuzu, Yunus, Kartal) bilerek yok.
ANIMAL_STEMS = ("kedi", "köpe", "yavru", "hayvan", "patili", "can dost", "papağan", "maymun", "panda", "tilki",
                "sincap", "kaplumbağa", "penguen", "zürafa", "inek", "buzağı", "keçi", "eşek", "ördek", "horoz",
                "tavşan", "baykuş", "kuşu", "kuşlar", "fili", "filler", "ayıyı", "yavrusu", "kirpi", "hamster",
                "kanguru", "koala", "fok", "yunusu", "yunuslar")
ANIMAL_EMOJIS = set("🐶🐱🐕🐈🐾🐒🐵🐧🐼🦊🐰🐇🐴🐄🐮🐑🐐🦆🐓🐘🦁🐯🐻🐨🦒🐢🐿🦜🐹🦔🐬🦭")
# User's look-back windows (2026-12-08, second version): X pages 24 hours, breaking news 2 hours, other RSS 30 minutes
MAX_X_AGE_HOURS = int(os.getenv("MAX_X_AGE_HOURS", "24"))
MAX_RSS_BREAKING_AGE_MINUTES = int(os.getenv("MAX_RSS_BREAKING_AGE_MINUTES", "120"))
# A normal story waits until it is 135 minutes old; GitHub runs every 15 minutes, so it may be picked up a little later
MAX_RSS_NORMAL_AGE_MINUTES = int(os.getenv("MAX_RSS_NORMAL_AGE_MINUTES", "30"))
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
    page_name: str | None = None
    image_url: str | None = None
    views: int = 0


def log(message: str) -> None:
    print(f"[news-status] {message}", flush=True)


# Broken Turkish characters: UTF-8 bytes read as Latin-1/Windows-1252 ("Ä±" for "ı", "ÅŸ" for "ş", "â€™" for "’")
_MOJIBAKE_RUN = re.compile("[Â-Åâ][\u0080-¿ŒœŠšŸŽžƒˆ˜–-™]+")


def _fix_mojibake_run(match: re.Match) -> str:
    run = match.group()
    for encoding in ("cp1252", "latin-1"):
        try:
            return run.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return run


def fix_text(text: str) -> str:
    """Undo double HTML escaping (&amp;#039;) and UTF-8 read as Latin-1, so Turkish letters show correctly."""
    if not text:
        return text or ""
    for _ in range(3):
        unescaped = html.unescape(text)
        if unescaped == text:
            break
        text = unescaped
    return _MOJIBAKE_RUN.sub(_fix_mojibake_run, text)


def _decode_html(raw: bytes, content_type: str = "") -> str:
    """Decode a page with its declared charset; Turkish sites in Windows-1254 lose their letters as UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    declared = re.search(r"charset=[\"']?([\w-]+)", content_type or "", re.IGNORECASE)         or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", raw[:4096], re.IGNORECASE)
    names = []
    if declared:
        value = declared.group(1)
        names.append(value.decode("ascii", "ignore") if isinstance(value, bytes) else value)
    names += ["cp1254", "iso-8859-9"]
    for name in names:
        try:
            return raw.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _contains_news_term(text: str, term: str) -> bool:
    normalized = unicodedata.normalize("NFC", term.casefold()).strip()
    if not normalized:
        return False
    if " " in normalized:
        return normalized in unicodedata.normalize("NFC", text.casefold())
    return re.search(r"(?<!\w)" + re.escape(normalized) + r"(?!\w)", text, re.UNICODE) is not None


# User's rule: no Turkish domestic politics (parties, ministers, parliament, elections).
# Matched as word prefixes so Turkish suffixes count ("bakan" -> "bakanı", "bakanlığı").
POLITICAL_TERMS = (
    # parties
    "akp", "ak parti", "chp", "mhp", "iyi parti", "dem parti", "hdp", "yeniden refah",
    "zafer partisi", "deva partisi", "gelecek partisi", "saadet partisi", "türkiye işçi partisi",
    "büyük birlik partisi", "bbp", "memleket partisi", "anahtar parti", "emep", "partisi", "partili",
    # offices and institutions
    "cumhurbaşkan", "bakan", "tbmm", "meclis", "milletvekil", "belediye başkan", "başkanvekil",
    "kabine", "muhalefet", "iktidar", "seçim", "seçmen", "ysk", "anket", "genel başkan",
    "il başkan", "ilçe başkan", "grup başkan", "kayyum", "kayyım",
    # politicians
    "erdoğan", "özgür özel", "bahçeli", "imamoğlu", "mansur yavaş", "kılıçdaroğlu", "davutoğlu",
    "babacan", "ümit özdağ", "özdağ", "erbakan", "akşener", "dervişoğlu", "bakırhan", "hatimoğulları",
    "kurtulmuş", "cevdet yılmaz", "sarıgül", "hakan fidan", "ali yerlikaya", "mehmet şimşek",
)


BLOCK_DOMESTIC_POLITICS = os.getenv("BLOCK_DOMESTIC_POLITICS", "false").lower() == "true"


def is_domestic_politics(story: "Story") -> bool:
    # Turkish-aware lowercase: plain casefold turns "İ" into "i" + combining dot
    text = f"{story.title} {story.summary}".replace("İ", "i").replace("I", "ı").lower()
    return any(re.search(r"(?<!\w)" + re.escape(term), text) for term in POLITICAL_TERMS)


def _quake_text(text: str) -> str:
    """2026-12-22: Bursa haberinde derinlik (6,29 km) buyukluk sanildi. Derinlik, uzaklik, saat, tarih ve sayimlar cikarilir."""
    text = re.sub(r"\d+(?:[.,]\d+)?\s*(?:km|kilometre|metre|dakika|saniye|saat|gün|kez|kişi|bin|yıl|ay)\w*", " ", text)
    text = re.sub(r"(?:saat\w*\s*)?\b\d{1,2}[.:]\d{2}(?:[.:]\d{2})?['’](?:t|d)\w+", " ", text)
    text = re.sub(r"\bsaat\w*\s*\d{1,2}[.:]\d{2}(?:[.:]\d{2})?", " ", text)
    text = re.sub(r"derinli\w*[^0-9.!?]{0,20}\d+(?:[.,]\d+)?", " ", text)
    return re.sub(r"\b\d{1,2}\s+(?:ocak|şubat|mart|nisan|mayıs|haziran|temmuz|ağustos|eylül|ekim|kasım|aralık)\w*", " ", text)


def has_major_earthquake(text: str, minimum: float = 4.5) -> bool:
    normalized = _quake_text(unicodedata.normalize("NFC", text).casefold())
    if not _contains_news_term(normalized, "deprem"):
        return False
    patterns = (
        r"(\d+(?:[.,]\d+)?)\s*(?:büyüklüğünde|şiddetinde)?[^.!?]{0,35}deprem",
        r"deprem[^0-9]{0,35}(\d+(?:[.,]\d+)?)\s*(?:büyüklüğünde|şiddetinde)?",
    )
    for pattern in patterns:
        for match in re.finditer(pattern, normalized, re.IGNORECASE):
            try:
                magnitude = float(match.group(1).replace(",", "."))
            except ValueError:
                continue
            if 0.0 < magnitude < 10.0 and magnitude >= minimum:
                return True
    return False


def is_immediate_story(story: Story) -> bool:
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()
    return (any(_contains_news_term(text, word) for word in URGENT_WORDS)
            or has_major_earthquake(text)
            or any(_contains_news_term(text, word) for word in VIRAL_WORDS + FUNNY_WORDS)
            or any(char in FUNNY_EMOJIS for char in text))


EVENT_STOP_WORDS = {"dakika", "son", "yeni", "güncel", "gelişme", "açıklama", "olay", "yıl", "yıllık", "kez", "sayı", "iddiası", "iddia", "video", "görüntü", "paylaşım", "haber", "sonrası", "bugün"}


def story_fingerprint(story: Story) -> str:
    text = unicodedata.normalize("NFKC", f"{story.title} {story.summary}").casefold()
    text = re.sub(r"https?://\S+", " ", text)
    tokens = re.findall(r"[^\W_]+", text, re.UNICODE)
    significant = [token for token in tokens if token not in EVENT_STOP_WORDS and not token.isdigit()]
    if not significant:
        significant = tokens
    return " ".join(significant[:36])


def headline_similarity(left: str, right: str) -> float:
    a = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", left).casefold(), re.UNICODE)) - EVENT_STOP_WORDS
    b = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", right).casefold(), re.UNICODE)) - EVENT_STOP_WORDS
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def story_priority(story: Story) -> int:
    # User's order: X pages and videos first, then breaking RSS, then other RSS
    from_x = story.source.startswith(SOCIAL_PREFIXES)
    if from_x and story.video_url:
        return 5
    if from_x:
        return 4
    if story.video_url:
        return 3
    if is_immediate_story(story):
        return 2
    return 1


# User's rule (2026-12-08, night): other RSS every 6h15m wherever the bot runs
os.environ.setdefault("MIN_POST_INTERVAL_MINUTES", "435")
# Breaking news no longer skips the interval; set to "true" to post verified emergencies at once again
EMERGENCY_IMMEDIATE = os.getenv("EMERGENCY_IMMEDIATE", "false").lower() == "true"  # user 2026-12-14: only special days go out at once
# User's rule (2026-12-08, night): each kind of story has its own timer, counted from this
# bot's last post of the same kind:
#   X page stories with a video ("important"): every 4h15m
#   breaking RSS news: every 5h15m
#   other RSS (and X posts without a video): every 6h15m (MIN_POST_INTERVAL_MINUTES)
os.environ.setdefault("X_VIDEO_INTERVAL_MINUTES", "255")
os.environ.setdefault("BREAKING_RSS_INTERVAL_MINUTES", "315")
# Any two posts stay at least this far apart, whatever their kind, so the Status is not flooded
# (user, 2026-12-08 night: 3h15m, raised from 30 min - too many Status posts)
os.environ.setdefault("ANY_POST_MIN_GAP_MINUTES", "195")
# User's priority posts (X funny/viral/violent videos, "went viral" news) skip the 2h15m wait
# but keep at least this gap so the Status is not flooded
# User's rule (2026-12-08, night): instant posts are back; two instant posts stay 3h15m apart
# (raised from 2h15m: too many WhatsApp Status posts)
os.environ.setdefault("PRIORITY_MIN_INTERVAL_MINUTES", "195")
# 2026-12-19 kullanici: silahli saldiri haberleri hemen; iki saldiri paylasimi arasi en az 30 dk
os.environ.setdefault("ATTACK_MIN_INTERVAL_MINUTES", "195")   # 2026-12-21 kullanici: 3 saat 15 dk
ATTACK_WORDS = ("silahlı saldırı", "silahla vuruldu", "silahla vurdu", "kurşunlandı", "kurşun yağdırdı", "ateş açtı",
                "ateş açıldı", "silahlı kavga", "pompalı tüfek", "tabancayla", "vurularak", "silahla yaralandı")
# Text-only breaking posts (no image or video) keep at least this gap from the last post
os.environ.setdefault("BREAKING_TEXT_MIN_INTERVAL_MINUTES", "375")
# A normal post waits at least this long after any post (also after an emergency one)
os.environ.setdefault("NORMAL_AFTER_ANY_POST_MINUTES", "135")
BREAKING_MAX_AGE_MINUTES = int(os.getenv("BREAKING_MAX_AGE_MINUTES", "30"))
# Normal RSS stories used to wait until 135 minutes old; with a 2-hour look-back that would let none through
RSS_NORMAL_DELAY_MINUTES = int(os.getenv("RSS_NORMAL_DELAY_MINUTES", "0"))
# An X video with this many views counts as viral even without a keyword
VIRAL_X_VIEWS = int(os.getenv("VIRAL_X_VIEWS", "50000"))

# Signs that something caught on in social media (not just any "record" or "trend")
SOCIAL_VIRAL_WORDS = ("viral ol", "viral hal", "sosyal medyada", "sosyal medyanın gündem", "gündem oldu", "gündem yarattı", "ilgi gördü",
                      "yoğun ilgi", "çok konuşuldu", "izlenme rekoru", "paylaşım rekoru", "milyonlarca kez izlendi", "beğeni yağdı",
                      "gündemden düşmüyor", "yorum yağmuruna", "kullanıcıların ilgisini", "şaşkına çevirdi", "ilginç anlar")
# Police, public order and security (user's 3rd priority)
POLICE_WORDS = ("polis", "jandarma", "operasyon", "gözaltı", "gözaltına", "yakalandı", "tutuklandı", "asayiş", "suç örgütü",
                "çete", "kaçakçılık", "trafik kazası", "iş kazası", "kayıp", "aranıyor", "kovalamaca")
# Earthquake, disaster and rescue (user's 4th priority)
DISASTER_WORDS = ("deprem", "sarsıntı", "tsunami", "yangın", "orman yangını", "sel", "su baskını", "heyelan", "çığ", "fırtına",
                  "hortum", "kasırga", "afad", "arama kurtarma", "kurtarma çalışma", "enkaz", "meteorolojik uyarı", "turuncu kod", "kırmızı kod")
# Shootings, killings, fights caught on video
VIOLENCE_WORDS = ("silahla", "silahlı", "vuruldu", "vurdu", "vurarak", "vurulan", "kurşun", "ateş açtı", "ateş açıldı",
                  "öldürdü", "öldürüldü", "öldürülen", "öldürme", "cinayet", "bıçak", "kavga", "linç", "darp",
                  "dövdü", "dövüldü", "dövmeye", "döverek", "döverken", "darbetti", "darbeden", "tekme", "yumruk", "saldırdı", "saldırı anı", "dehşet", "vahşet")
# "Very important" breaking news: mass-casualty, terror, war and disaster events (not every "son dakika" label)
MAJOR_EVENT_WORDS = ("terör saldırısı", "terörist saldırı", "bombalı saldırı", "bombalı araç", "canlı bomba", "intihar saldırısı",
                     "patlama", "rehine", "uçak düştü", "uçak kazası", "helikopter düştü", "tren kazası", "katliam",
                     "füze saldırısı", "hava saldırısı", "savaş ilan", "savaş başladı", "darbe girişimi", "tsunami",
                     "sel felaketi", "olağanüstü hal", "şehit oldu", "şehit düştü", "şehit edildi", "şehidimiz",
                     "çok sayıda ölü", "çok sayıda yaralı", "yüzlerce", "toplu ölüm", "nükleer")
_TR_NUMBERS = {"üç": 3, "dört": 4, "beş": 5, "altı": 6, "yedi": 7, "sekiz": 8, "dokuz": 9, "on": 10}


def _text_of(story: Story) -> str:
    return unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()


def death_count(text: str) -> int:
    """Largest stated death toll: '5 kişi öldü', 'üç kişi hayatını kaybetti', '12 ölü'... 0 when none."""
    largest = 0
    for match in re.finditer(r"(\d+|üç|dört|beş|altı|yedi|sekiz|dokuz|on)\s*(?:kişi(?:nin)?\s*)?(?:öldü|ölü\b|hayatını kaybetti|can verdi|yaşamını yitirdi|şehit)", text):
        token = match.group(1)
        largest = max(largest, int(token) if token.isdigit() else _TR_NUMBERS.get(token, 0))
    return largest


def has_many_deaths(text: str, minimum: int = 3) -> bool:
    return death_count(text) >= minimum


# A war or attack is "very important" for this Status when it concerns Turkey; abroad it needs 5+ deaths
TURKEY_WORDS = ("türkiye", "türk", "tsk", "mehmetçik", "şehit", "şehidimiz", "ankara", "istanbul", "izmir", "adana", "adıyaman",
                "afyon", "ağrı", "aksaray", "amasya", "antalya", "ardahan", "artvin", "aydın", "balıkesir", "bartın", "batman",
                "bayburt", "bilecik", "bingöl", "bitlis", "bolu", "burdur", "bursa", "çanakkale", "çankırı", "çorum", "denizli",
                "diyarbakır", "düzce", "edirne", "elazığ", "erzincan", "erzurum", "eskişehir", "gaziantep", "giresun", "gümüşhane",
                "hakkari", "hatay", "ığdır", "ısparta", "mersin",  # Ordu, Tokat and Batman left out: also common words "kahramanmaraş", "karabük", "karaman", "kars", "kastamonu",
                "kayseri", "kilis", "kırıkkale", "kırklareli", "kırşehir", "kocaeli", "konya", "kütahya", "malatya", "manisa",
                "mardin", "muğla", "muş", "nevşehir", "niğde", "osmaniye", "rize", "sakarya", "samsun", "siirt", "sinop",
                "sivas", "şanlıurfa", "şırnak", "tekirdağ", "trabzon", "tunceli", "uşak", "van", "yalova", "yozgat", "zonguldak")


def is_turkey_related(text: str) -> bool:
    return any(_contains_news_term(text, word) for word in TURKEY_WORDS)


# 2026-12-27 kullanici: "ilker gumusoluk da listeye ekle, komik seyleri oluyor bazen". Komedyenin aciklamasinda
# "komik" yazmaz; bu sayfalarin VIDEOLARI komik sayilir, reklam/bilet duyurulari sayilmaz.
COMEDY_PAGES = {"instagram.com/ilkergumusoluk"}
COMEDY_AD_RE = re.compile(r"çekiliş|indirim|satın al|sipariş|sponsor|reklam|#?iş ?birliği|kampanya|bilet|link(?:i|te)?\b", re.I)


def is_comedy_video(story: Story) -> bool:
    return bool(story.source in COMEDY_PAGES and story.video_url and not COMEDY_AD_RE.search(f"{story.title} {story.summary}"))


def is_priority_social(story: Story) -> bool:
    """User's first choice: funny/viral X videos, violent videos, and news about something that went viral."""
    text = _text_of(story)
    from_x = story.source.startswith(SOCIAL_PREFIXES)
    viral = any(_contains_news_term(text, word) for word in SOCIAL_VIRAL_WORDS)
    funny = any(_contains_news_term(text, word) for word in FUNNY_WORDS) or any(char in FUNNY_EMOJIS for char in text) or is_comedy_video(story)
    violent = any(_contains_news_term(text, word) for word in VIOLENCE_WORDS)
    if viral:
        return True                       # "viral oldu", "sosyal medyada ilgi gördü"
    if story.video_url and violent:
        return True                       # shooting / killing / fight videos, X or RSS
    if from_x and story.video_url and (funny or story.views >= VIRAL_X_VIEWS):
        return True                       # funny or widely watched X videos
    return False


def story_priority(story: Story) -> int:
    """User's fixed order (2026-12-08 prompt): funny X videos, viral videos, police/security,
    disaster/rescue, other X videos, breaking RSS, other RSS."""
    text = _text_of(story)
    from_x = story.source.startswith(SOCIAL_PREFIXES)
    funny = any(_contains_news_term(text, word) for word in FUNNY_WORDS) or any(char in FUNNY_EMOJIS for char in text) or is_comedy_video(story)
    viral = any(_contains_news_term(text, word) for word in SOCIAL_VIRAL_WORDS) or (from_x and story.views >= VIRAL_X_VIEWS)
    if (funny and (story.video_url or from_x)) or is_animal_video(story):
        return 9                          # funny real videos (X first, RSS "görenleri güldürdü" videos too) + animal videos
    if viral and (story.video_url or from_x):
        return 8                          # surprising / viral videos
    if story.video_url and any(_contains_news_term(text, word) for word in POLICE_WORDS + VIOLENCE_WORDS):
        return 7                          # police, public order, security footage
    if any(_contains_news_term(text, word) for word in DISASTER_WORDS) and (story.video_url or from_x or is_immediate_story(story)):
        return 6                          # earthquake, disaster, rescue
    if from_x and story.video_url:
        return 5                          # other notable X videos
    if from_x:
        return 4
    if story.video_url:
        return 3
    if is_immediate_story(story):
        return 2                          # breaking RSS
    return 1                              # other RSS


REACTION_WORDS = ("tepki çekti", "tepki çeken", "tepki yağdı", "tepki gösterdi", "tepkilere neden", "tepki topladı",
                  "tartışma yarattı", "tartışma konusu", "tartışma başlattı", "beğeni topladı", "takdir topladı")



def oncelik_sirasi(story: "Story") -> tuple:
    """2026-12-20 kullanici: "Onceligimiz videolu haberler, komikler, viral olanlar; ama en oncelik komikler."
    Sira: komik > viral > videolu > resimli."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()
    viral = (getattr(story, "views", 0) or 0) >= VIRAL_X_VIEWS or any(
        _contains_news_term(text, w) for w in VIRAL_WORDS + SOCIAL_VIRAL_WORDS)
    return (is_funny_story(story), viral, bool(story.video_url), bool(story.image_url))

# 2026-12-21 kullanici: "Hindistan haberi gorursen X'te hemen paylas." Yalniz X kaynakli haberler.
os.environ.setdefault("INDIA_MIN_INTERVAL_MINUTES", "195")
INDIA_STEMS = ("hindistan", "hintli", "yeni delhi", "mumbai", "bollywood")


def is_india_x_story(story: Story) -> bool:
    if "x.com/" not in (story.source or "") and "x.com/" not in (story.link or ""):
        return False
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()
    return any(re.search(r"(?<!\w)" + re.escape(s), text) for s in INDIA_STEMS)


def is_attack_story(story: Story) -> bool:
    """Silahli saldiri / vurulma haberi (kullanici 2026-12-19: bunlar hemen paylasilir)."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()
    return any(_contains_news_term(text, w) for w in ATTACK_WORDS)


# 2026-12-20 kullanici: "deprem haberlerini paylas, 5 ustu olanlari hemen paylas".
# AFAD'in resmi deprem listesi her turda okunur; DEPREM_MIN_MAG (4.0) ve ustu Turkiye depremleri haber olur
# (normal sira), DEPREM_HEMEN_MIN_MAG (5.0) ve ustu her depremi (AFAD ya da haber sitesi) tum sayaclari atlayip hemen paylasir.
AFAD_SOURCE = "deprem.afad.gov.tr"
DEPREM_MIN_MAG = float(os.getenv("DEPREM_MIN_MAG", "4.0"))
DEPREM_HEMEN_MIN_MAG = float(os.getenv("DEPREM_HEMEN_MIN_MAG", "5.0"))


def fetch_afad() -> list[Story]:
    now = dt.datetime.now(dt.timezone.utc)
    params = urlencode({"start": (now - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S"),
                                     "end": now.strftime("%Y-%m-%dT%H:%M:%S"), "minmag": DEPREM_MIN_MAG,
                                     "orderby": "timedesc", "limit": 20})
    try:
        import urllib.request
        req = urllib.request.Request(f"https://deprem.afad.gov.tr/apiv2/event/filter?{params}", headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            events = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        log(f"AFAD deprem listesi okunamadi ({type(exc).__name__})")
        return []
    stories = []
    for ev in events if isinstance(events, list) else []:
        try:
            mag = float(ev.get("magnitude") or 0)
            when = dt.datetime.fromisoformat(str(ev["date"])[:19]).replace(tzinfo=dt.timezone.utc)
        except (KeyError, ValueError):
            continue
        if mag < DEPREM_MIN_MAG:
            continue
        yer = str(ev.get("location") or ev.get("province") or "").strip()
        ulke = str(ev.get("country") or "").strip()
        if ulke and ulke.casefold() not in ("türkiye", "turkiye", "turkey"):
            yer = f"{yer} ({ulke})" if ulke not in yer else yer
        derinlik = str(ev.get("depth") or "").strip()
        saat = (when + dt.timedelta(hours=3)).strftime("%H:%M")
        title = f"Son dakika: {yer} merkezli {mag:.1f} büyüklüğünde deprem"
        summary = (f"AFAD: Saat {saat}'te {yer} merkezli {mag:.1f} büyüklüğünde deprem meydana geldi."
                   + (f" Derinlik {derinlik} km." if derinlik else ""))
        stories.append(Story(title=title, link=f"https://deprem.afad.gov.tr/event-detail/{ev.get('eventID')}",
                             source=AFAD_SOURCE, published=when, summary=summary, video_url=None, score=90))
    return stories


def quake_magnitude(story: Story) -> float:
    """Haberdeki en buyuk deprem buyuklugu (yoksa 0)."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()
    if not _contains_news_term(text, "deprem"):
        return 0.0
    text = _quake_text(text)
    best = 0.0
    for pattern in (r"(\d+(?:[.,]\d+)?)\s*(?:büyüklüğünde|şiddetinde)?[^.!?]{0,35}deprem",
                    r"deprem[^0-9]{0,35}(\d+(?:[.,]\d+)?)\s*(?:büyüklüğünde|şiddetinde)?"):
        for match in re.finditer(pattern, text):
            try:
                value = float(match.group(1).replace(",", "."))
            except ValueError:
                continue
            if 0.0 < value < 10.0:
                best = max(best, value)
    return best


def is_big_quake(story: Story) -> bool:
    """Taze, DEPREM_HEMEN_MIN_MAG ve ustu bir deprem (yil donumu, dava, soru basligi degil)."""
    if not story.published or (dt.datetime.now(dt.timezone.utc) - story.published).total_seconds() > MAX_RSS_BREAKING_AGE_MINUTES * 60:
        return False
    text = _text_of(story)
    if "?" in story.title or any(_contains_news_term(text, w) for w in PAST_EVENT_WORDS + CUMULATIVE_WORDS):
        return False
    return quake_magnitude(story) >= DEPREM_HEMEN_MIN_MAG


def quake_already_posted(state_path: str, story: Story) -> bool:
    """Ayni buyuklukte bir deprem son 3 saatte paylasildiysa (AFAD + haber sitesi ayni olayi iki kez atmasin)."""
    try:
        with open(state_path + ".deprem", encoding="utf-8") as file:
            kayit = json.load(file)
    except (OSError, ValueError):
        kayit = []
    mag = quake_magnitude(story); now = time.time(); text = _text_of(story)
    # Ayni buyukluk + ayni yer (il/ilce adi haberde geciyor) 7 gun icinde = ayni deprem; yer bilinmiyorsa 3 saat
    return any(abs(item.get("m", 0) - mag) <= 0.15 and (
        (now - item.get("t", 0) < 7 * 86400 and any(_contains_news_term(text, w) for w in item.get("y", [])))
        or (not item.get("y") and now - item.get("t", 0) < 3 * 3600)
        # 2026-12-20 kullanici: Van 5,7 depremi 05:45'te ve 19:xx'te iki kez paylasildi -> ayni buyukluk 48 saat icinde ayni deprem
        or now - item.get("t", 0) < 48 * 3600) for item in kayit)


def deprem_takip_haberi(state_path: str, story: Story) -> bool:
    """2026-12-20 kullanici: "Deprem haberini birkac kez paylasmissin." Son 24 saatte bir deprem paylasildiysa,
    'deprem' gecen diger haberler (ayni depremin ardindan gelen aciklama, hasar, fay yorumu, panik, konut, baska
    ulkedeki deprem vb.) paylasilmaz. Yeni ve buyuk bir deprem (daha once kaydedilmemis) bunun disindadir."""
    text = _text_of(story)
    if not _contains_news_term(text, "deprem"):
        return False
    try:
        with open(state_path + ".deprem", encoding="utf-8") as file:
            kayit = json.load(file)
    except (OSError, ValueError):
        kayit = []
    if not any(time.time() - item.get("t", 0) < 24 * 3600 for item in kayit):
        return False
    return not (is_big_quake(story) and not quake_already_posted(state_path, story))


# 2026-12-22 kullanici: "Deprem ya da coken binalar oluyor misal Konya da, bu haberi de aniden paylas,
# paylasimlari arasi da 3 saat 15 dk olsun".
_BUILDING = (r"(?:bina|apartman|gökdelen|rezidans|inşaat|iş\s*han|iş\s*merkez|otel|okul|hastane|cami|minare|fabrika|köprü|viyadük|"
             r"gecekondu|konak|tribün|düğün\s+salon|avm)")
COLLAPSE_RE = re.compile(r"\b" + _BUILDING + r"\w*(?:\s+[^\s.!?:;]+){0,3}?\s+çök(?:tü|en|me|müş|erek|ünce)\w*|"
                         r"\bçöken\s+(?:[^\s.!?:;]+\s+){0,3}?" + _BUILDING + r"|\b(?:katlı|kerpiç|ahşap|metruk)\s+ev\w*\s+(?:kısmen\s+)?çöktü|\bkat\w*\s+çöktü|\binşaat\w*\s+göçük", re.I)
# Yorum, sorusturma, ilan, eski olay, mecaz: yeni bir cokme haberi degil
COLLAPSE_SKIP_RE = re.compile(r"\?|\b(?:neden|nedir|nasıl|nerede|ne\s+diyor|uzman\w*|ilan\w*|skandal|komşu\w*|öncesi\w*|önceki|gözalt\w*|tutukla\w*|"
                              r"şüpheli\w*|ruhsat\w*|rapor\w*|isimleri?|kimdir|iddia\w*|dava\w*|duruşma|mahkeme|sanık\w*|iddianame|bilirkişi|"
                              r"yıl\s*dönüm\w*|anma\b|anıldı|yıl\s+önce|yıllar\s+önce|cenaze\w*|defne\w*|uğurlan\w*|taziye|başsağlığı|tatbikat|"
                              r"film\w*|dizi\w*|oyun\w*|iskele\w*|asansör\w*|kontrollü|yıkım\w*|deprem\w*|sis\b|sistem\w*|piyasa\w*|borsa|"
                              r"fiyat\w*|satış\w*|sektör\w*|maliyet\w*|soruşturma\w*|açıklama\w*)", re.I)


def _collapse_title(title: str) -> bool:
    # "I" kucultulunce "ı" olsun ki "BİNA ÇÖKTÜ" de taninsin
    title = unicodedata.normalize("NFC", title).replace("İ", "i").replace("I", "ı").lower()
    return bool(COLLAPSE_RE.search(title)) and not COLLAPSE_SKIP_RE.search(title)


def _title_cities(title: str) -> set[str]:
    # Belirsiz adlar (Van, Ordu...) yalniz ekle sayilir; story_cities kurali
    return set(story_cities(Story(title=title, link="", source="", published=None, summary="", video_url=None, score=0)))


def is_collapse_news(story: Story) -> bool:
    """Turkiye'de yeni coken bina haberi (en fazla MAX_RSS_BREAKING_AGE_MINUTES dakikalik)."""
    if not story.published or (dt.datetime.now(dt.timezone.utc) - story.published).total_seconds() > MAX_RSS_BREAKING_AGE_MINUTES * 60:
        return False
    if not _collapse_title(story.title) or not is_turkish(story) or _tells_past_year(_text_of(story)):
        return False
    if _title_cities(story.title):
        return True
    if any(re.search(r"(?<!\w)" + re.escape(place) + r"(?:['’]\w+|\b)", f"{story.title} {story.summary}") for place in FOREIGN_PLACES):
        return False
    return bool(story_cities(story)) or is_turkey_related(_text_of(story))


def collapse_already_posted(state_path: str, story: Story, recent_titles: list[str]) -> bool:
    """Ayni cokme bir kez paylasilir: ayni ilde 7 gun, il bilinmiyorsa 48 saat."""
    cities = _title_cities(story.title) or set(story_cities(story))
    week = [title for title in load_recent_titles(state_path, hours=168) if _collapse_title(title)]
    fresh = [title for title in load_recent_titles(state_path, hours=48) + list(recent_titles) if _collapse_title(title)]
    if any(cities & _title_cities(title) for title in week + fresh):
        return True
    return any(not cities or not _title_cities(title) for title in fresh)


def is_disaster_now(story: Story) -> bool:
    return is_big_quake(story) or is_collapse_news(story)


# 2026-12-22: sunucudaki yedek bot da paylasabiliyor (Konya haberi 16:01); onun paylasimi bu botun
# kaydinda olmadigi icin son deprem/cokme ve sehit saati WhatsApp Durum gecmisinden de okunur.
STATUS_SEEN: dict[str, float] = {}


def note_status_seen(headline: str, stamp: float) -> None:
    kind = None
    if headline.startswith(MARTYR_LINE):
        kind = "martyr"
    elif _collapse_title(headline) or quake_magnitude(Story(title=headline, link="", source="", published=None, summary="",
                                                            video_url=None, score=0)) >= DEPREM_HEMEN_MIN_MAG:
        kind = "disaster"
    elif is_school_attack_now(Story(title=headline, link="", source="", published=None, summary="", video_url=None, score=0)):
        kind = "school"
    elif is_explosion_now(Story(title=headline, link="", source="", published=None, summary="", video_url=None, score=0)):
        kind = "blast"
    if kind:
        STATUS_SEEN[kind] = max(STATUS_SEEN.get(kind, 0.0), stamp)


def last_disaster_post(path: str) -> float | None:
    """Hemen paylasilan son deprem/cokme haberi (aralarindaki 3 saat 15 dk bundan sayilir)."""
    stamps = [STATUS_SEEN["disaster"]] if "disaster" in STATUS_SEEN else []
    for record in _read_state(path).values():
        if not record.get("disaster"):
            continue
        try:
            stamps.append(dt.datetime.fromisoformat(record["posted_at"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return max(stamps) if stamps else None


def save_quake(state_path: str, story: Story) -> None:
    try:
        with open(state_path + ".deprem", encoding="utf-8") as file:
            kayit = json.load(file)
    except (OSError, ValueError):
        kayit = []
    now = time.time()
    yer = re.search(r"dakika: (.+?) merkezli", story.title)
    kelimeler = [w for w in re.findall(r"[^\W\d_]{3,}", (yer.group(1) if yer else "").casefold()) if w not in ("merkezli", "km")]
    kayit = [item for item in kayit if now - item.get("t", 0) < 30 * 86400] + [{"t": now, "m": quake_magnitude(story), "y": kelimeler, "b": story.title[:120]}]
    try:
        with open(state_path + ".deprem", "w", encoding="utf-8") as file:
            json.dump(kayit, file, ensure_ascii=False)
    except OSError as exc:
        log(f"deprem kaydi yazilamadi ({type(exc).__name__})")


def is_instant_social(story: Story) -> bool:
    """User's rule: funny, funny-emoji, viral, 'got attention on social media' or 'drew reactions' stories go out at once."""
    text = _text_of(story)
    return (any(_contains_news_term(text, word) for word in FUNNY_WORDS)
            or any(char in FUNNY_EMOJIS for char in text)
            or any(_contains_news_term(text, word) for word in SOCIAL_VIRAL_WORDS + REACTION_WORDS)
            or is_comedy_video(story)
            or (story.source.startswith(SOCIAL_PREFIXES) and story.views >= VIRAL_X_VIEWS))


def queue_rank(story: Story) -> int:
    """User's posting order: video stories always first (X, then RSS), then breaking RSS news,
    then other RSS; X posts without a video last."""
    from_x = story.source.startswith(SOCIAL_PREFIXES)
    if from_x and story.video_url:
        return 4
    if story.video_url:
        return 3
    if from_x:
        return 0
    if is_immediate_story(story):
        return 2
    return 1


def story_kind(story: Story) -> str:
    """User's three timers: 'x_video' (X page with a video), 'breaking' (breaking RSS), 'other'."""
    from_x = story.source.startswith(SOCIAL_PREFIXES)
    if from_x and story.video_url:
        return "x_video"
    if not from_x and is_immediate_story(story):
        return "breaking"
    return "other"


KIND_INTERVAL_ENV = {"x_video": "X_VIDEO_INTERVAL_MINUTES", "breaking": "BREAKING_RSS_INTERVAL_MINUTES",
                     "other": "MIN_POST_INTERVAL_MINUTES"}
KIND_LABEL = {"x_video": "X video", "breaking": "breaking RSS", "other": "other RSS"}


# Rule book section 8: 100-point importance score. Instant posts need a high score,
# regular posts at least a medium one; stories below are not posted at all.
INSTANT_MIN_SCORE = int(os.getenv("INSTANT_MIN_SCORE", "75"))
# User 2026-12-16: funny / laughing-emoji stories (😂🤣😁 ...) are the FIRST priority, then viral/reaction
# stories. They share the instant lane: any two instant posts (funny or viral) stay
# FUNNY_MIN_INTERVAL_MINUTES (3h15m) apart; funny ones skip the other timers; none reset the other timers.
FUNNY_IMMEDIATE = os.getenv("FUNNY_IMMEDIATE", "true").lower() == "true"
FUNNY_MIN_SCORE = int(os.getenv("FUNNY_MIN_SCORE", "60"))
os.environ.setdefault("FUNNY_MIN_INTERVAL_MINUTES", "195")


# User (2026-12-23): GTA 6 posts seen on the followed social pages go out at once (shared 3h15m timer)
GTA6_RE = re.compile(r"(?<!\w)#?(?:gta|grand\s+theft\s+auto)\s*[-:]?\s*(?:6|v[iı]\u0307?)(?![\w])", re.I)
GTA6_AD_RE = re.compile(r"çekiliş|indirim kodu|satın al|sipariş ver|sponsor|reklam|#işbirliği|iş birliği|kampanya|link(?:i)? (?:bio|profil)", re.I)


def is_gta6_story(story: Story) -> bool:
    if not (story.source or "").startswith(SOCIAL_PREFIXES):
        return False
    text = _text_of(story)
    return bool(GTA6_RE.search(text)) and not GTA6_AD_RE.search(text)


def is_animal_video(story: Story) -> bool:
    """Hayvanli video (2026-12-21 kullanici): yalniz videosu olan haberler."""
    if not story.video_url:
        return False
    text = _text_of(story)
    return (any(re.search(r"(?<!\w)" + re.escape(stem), text) for stem in ANIMAL_STEMS)
            or any(char in ANIMAL_EMOJIS for char in text))


def is_funny_story(story: Story) -> bool:
    text = _text_of(story)
    return (any(_contains_news_term(text, word) for word in FUNNY_WORDS) or any(char in FUNNY_EMOJIS for char in text)
            or is_animal_video(story) or is_comedy_video(story))
NORMAL_MIN_SCORE = int(os.getenv("NORMAL_MIN_SCORE", "60"))


def importance_score(story: Story, pool: list[Story] | None = None) -> int:
    """Güncellik 25 + sosyal ilgi 25 + haber değeri 20 + güvenilirlik 20 + görsel/video 10."""
    text = _text_of(story)
    from_x = story.source.startswith(SOCIAL_PREFIXES)
    # Güncellik (25): how fresh the story is
    age_minutes = max(0.0, (dt.datetime.now(dt.timezone.utc) - story.published).total_seconds() / 60) if story.published else 24 * 60
    freshness = 25 if age_minutes <= 60 else 22 if age_minutes <= 180 else 18 if age_minutes <= 360 else 14 if age_minutes <= 720 else 10
    # Sosyal ilgi ve viral etki (25)
    funny = any(_contains_news_term(text, word) for word in FUNNY_WORDS) or any(char in FUNNY_EMOJIS for char in text) or is_comedy_video(story)
    viral = any(_contains_news_term(text, word) for word in SOCIAL_VIRAL_WORDS)
    reaction = any(_contains_news_term(text, word) for word in REACTION_WORDS)
    social = 0
    if funny or viral:
        social = 22
    elif reaction:
        social = 18
    if from_x and story.views:
        social = max(social, 25 if story.views >= VIRAL_X_VIEWS else 18 if story.views >= VIRAL_X_VIEWS // 5 else 10)
    elif from_x and story.video_url:
        social = max(social, 12)
    # Haber değeri (20); very important breaking news also concerns everyone (social interest)
    if is_breaking(story):
        value = 20
        social = max(social, 18)
    elif any(_contains_news_term(text, word) for word in POLICE_WORDS + VIOLENCE_WORDS + DISASTER_WORDS) or is_immediate_story(story):
        value = 15
    elif funny or viral or reaction:
        value = 12
    else:
        value = 10
    # Güvenilirlik (20): RSS outlets above X accounts; +4 when another source reports the same event
    reliability = 12 if from_x else 16
    if pool and any(other is not story and other.source != story.source and same_event(story.title, other.title) for other in pool):
        reliability += 4
    # Görsel ve video etkisi (10)
    media = 10 if story.video_url else 6 if story.image_url else 0
    if story.source == AFAD_SOURCE:  # 2026-12-20: resmi deprem kaydi; gorseli olmasa da haber karti ile gider
        social = max(social, 18); reliability = 20
    return min(100, freshness + social + value + reliability + media)


def video_first_key(story: Story, pool: list[Story] | None = None):
    """Sort key: videos first, then importance score."""
    return (bool(story.video_url), importance_score(story, pool), story.score)


_TR_CHARS = set("çğıöşüÇĞİÖŞÜ")
_TR_COMMON = {"ve", "bir", "bu", "için", "ile", "da", "de", "olarak", "sonra", "oldu", "olan", "gibi", "çok", "en", "ne", "mi", "değil", "var", "yok", "son", "dakika"}
_EN_COMMON = {"the", "and", "of", "to", "in", "is", "with", "for", "on", "are", "was", "this", "that", "from", "by", "has", "have", "will"}


def is_turkish(story: Story) -> bool:
    """User's rule: only Turkish news. Rejects stories that read as another language."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}")
    words = re.findall(r"[^\W\d_]+", text.casefold())[:80]
    if not words:
        return False
    tr_chars = sum(1 for char in text if char in _TR_CHARS)
    tr_words = sum(1 for word in words if word in _TR_COMMON)
    en_words = sum(1 for word in words if word in _EN_COMMON)
    if tr_chars >= 2 or tr_words >= 2:
        return en_words <= tr_words + tr_chars  # mostly Turkish
    # No Turkish letters or words: accept only very short texts without English markers
    return en_words == 0 and len(words) <= 6


def is_breaking(story: Story) -> bool:
    """Only very important fresh news is posted at once: terror, war, disasters, mass casualties, strong earthquakes."""
    if not story.published:
        return False
    if (dt.datetime.now(dt.timezone.utc) - story.published).total_seconds() / 60 > BREAKING_MAX_AGE_MINUTES:
        return False
    text = _text_of(story)
    # Court cases, anniversaries and memorials about a past event are not a live emergency
    if any(_contains_news_term(text, word) for word in PAST_EVENT_WORDS):
        return False
    # Totals built up over months ("1 Nisan'dan bu yana 6 kişi") and question/analysis pieces
    # ("... neden artıyor?") are not a single fresh event
    if "?" in story.title or any(_contains_news_term(text, word) for word in CUMULATIVE_WORDS):
        return False
    # Only very important news: terror, war, disasters, 5+ deaths, earthquakes of magnitude 5 or more
    if has_many_deaths(text, minimum=5) or has_major_earthquake(text, minimum=5.0):
        return True
    if not any(_contains_news_term(text, word) for word in MAJOR_EVENT_WORDS):
        return False
    # An attack or clash abroad with a small stated toll ("Afganistan'da karakol vuruldu: 3 ölü")
    # is ordinary world news, not very important breaking news for this Status
    if not is_turkey_related(text) and 0 < death_count(text) < 5:
        return False
    return True


CUMULATIVE_WORDS = ("bu yana", "bugüne kadar", "yıl başından", "yılbaşından", "toplamda", "toplam", "son bir yılda", "son bir ayda",
                    "geçen yıl", "her yıl", "yılda", "ayda", "neden", "nedir", "nasıl", "istatistik", "rapor", "analiz", "araştırma")
PAST_EVENT_WORDS = ("dava", "davası", "davasında", "duruşma", "mahkeme", "iddianame", "sanık", "hapis cezası", "karar çıktı",
                    "yıl dönümü", "yıldönümü", "anma", "anıldı", "yıl önce", "yıllar önce", "belgesel", "tazminat")


def normal_story_too_young(story: Story) -> bool:
    """Normal RSS stories wait until they are 135 minutes old, as on the laptop bot."""
    if is_immediate_story(story) or story.source.startswith(SOCIAL_PREFIXES) or story.video_url or not story.published:
        return False
    return (dt.datetime.now(dt.timezone.utc) - story.published).total_seconds() / 60 < RSS_NORMAL_DELAY_MINUTES


def story_age_limit_minutes(story: Story) -> int:
    if story.source.startswith(SOCIAL_PREFIXES):
        return MAX_X_AGE_HOURS * 60
    if is_immediate_story(story) or is_martyr_news(story) or is_explosion_news(story) or is_attack_news(story):
        return MAX_RSS_BREAKING_AGE_MINUTES
    return MAX_RSS_NORMAL_AGE_MINUTES


def canonical_url(value: str) -> str:
    p = urlparse(value.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k.lower() not in TRACKING_KEYS]
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path.rstrip("/"), "", urlencode(query), ""))


def get_feed_urls() -> list[str]:
    try:
        response = requests.get(FEEDS_URL, headers={"User-Agent": USER_AGENT}, timeout=25)
        response.raise_for_status()
        text = response.text
    except Exception as exc:
        local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "feeds.txt")
        log(f"feed list unavailable ({type(exc).__name__}); using the local feeds.txt")
        try:
            with open(local, encoding="utf-8") as file:
                text = file.read()
        except OSError:
            return []
    urls = [line.strip() for line in text.splitlines() if line.strip().startswith(("https://", "http://")) and not line.lstrip().startswith("#")]
    return list(dict.fromkeys(urls))


# Sources whose posts are social posts (title = post text, '@handle | page' attribution). Instagram added 2026-12-19.
SOCIAL_PREFIXES = ("x.com/", "instagram.com/")


def resolve_source(url: str) -> tuple[str, str]:
    p = urlparse(url)
    if p.hostname and p.hostname.lower() in {"instagram.com", "www.instagram.com"}:
        return url, f"instagram.com/{p.path.strip('/').split('/')[0] or 'profile'}"
    if p.hostname and p.hostname.lower() in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}:
        handle = p.path.strip("/").split("/")[0]
        return url, f"x.com/{handle or 'profile'}"
    return url, (p.hostname or "feed").removeprefix("www.")


def _x_json_unescape(value: str) -> str:
    decoded = value
    for _ in range(4):
        previous = decoded
        try:
            candidate = json.loads('"' + decoded + '"')
        except (json.JSONDecodeError, TypeError):
            candidate = decoded
        decoded = html.unescape(candidate)
        decoded = decoded.replace("\\n", "\n").replace("\\r", "\r").replace("\\t", "\t")
        if decoded == previous:
            break
    return fix_text(decoded)


def is_gusholder_roundup(text: str) -> bool:
    # Turkish capital İ casefolds to "i" + U+0307 (combining dot), so "ÖNEMLİ" never matched
    # "önemli" and gusholder's daily roundups slipped through (2026-12-17). Drop the dot.
    normalized = unicodedata.normalize("NFKC", text).casefold().replace("\u0307", "")
    handle = urlparse(os.getenv("ROUNDUP_SOURCE_URL", "https://x.com/gusholderhaber")).path.strip("/").casefold()
    if handle and handle in {"gusholderhaber", "gusholder"}:
        roundup_markers = ("günün en önemli gelişmeleri", "türkiye gündemi", "gundem ozeti", "gündem özeti")
        if any(marker in normalized for marker in roundup_markers):
            return True
    return False


X_PROXY_SLOTS = threading.BoundedSemaphore(int(os.getenv("X_PROXY_PARALLEL", "3")))
IG_SLOTS = threading.BoundedSemaphore(int(os.getenv("IG_READER_PARALLEL", "1")))


def fetch_x_profile(profile_url: str, source: str) -> list[Story]:
    """Read public X profile timeline HTML without an RSS proxy; only public posts are parsed."""
    request_url = profile_url
    request_headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml", "Referer": "https://x.com/"}
    # X refuses GitHub's servers, so on GitHub the page is fetched through the TSArena server (deploy/oracle-x-proxy.sh)
    proxy = os.getenv("X_PROXY_URL", "").rstrip("/")
    if proxy:
        request_url = f"{proxy}/{urlparse(profile_url).path.strip('/').split('/')[0]}"
        request_headers["X-Api-Key"] = os.getenv("WAHA_API_KEY", "")
        # The TSArena server (Istanbul) slows many parallel connections from one foreign IP:
        # at most X_PROXY_PARALLEL X pages at a time through the proxy, with a longer wait.
        with X_PROXY_SLOTS:
            response = requests.get(request_url, headers=request_headers, timeout=45)
    else:
        response = requests.get(request_url, headers=request_headers, timeout=22)
    response.raise_for_status()
    page = response.text
    handle = urlparse(profile_url).path.strip("/").split("/")[0]
    script_blocks = re.findall(r'<script[^>]*>(.*?)</script>', page, re.DOTALL | re.IGNORECASE)
    timeline = max(script_blocks, key=lambda block: block.count('entry_id') + block.count('full_text'), default=page)
    tweet_objects = list(re.finditer(r'"tweet"\s*:\s*\{', timeline))
    if tweet_objects:
        tweet_spans = []
        for match in tweet_objects:
            start = match.end() - 1
            depth = 0
            quoted = False
            escaped = False
            end = None
            for position in range(start, len(timeline)):
                char = timeline[position]
                if quoted:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        quoted = False
                elif char == '"':
                    quoted = True
                elif char == '{':
                    depth += 1
                elif char == '}':
                    depth -= 1
                    if depth == 0:
                        end = position + 1
                        break
            if end:
                tweet_spans.append(timeline[start:end])
        blocks = tweet_spans
    else:
        text_positions = list(re.finditer(r'full_text[\\]*":[\\]*"(.+?)[\\]*",[\\]*"hashtag_entities', timeline, re.DOTALL))
        blocks = [timeline[m.start():text_positions[i + 1].start() if i + 1 < len(text_positions) else min(len(timeline), m.end() + 16000)] for i, m in enumerate(text_positions)]
    found: list[Story] = []
    screen_names = re.findall(r'screen_name[\\]*":[\\]*"([A-Za-z0-9_]+)', timeline)
    page_names = re.findall(r'"core"[\\]*:\\?\{[\\]*"name[\\]*":[\\]*"([^"\\]+)', timeline)
    if not page_names:
        page_names = re.findall(r'"name"\s*:\s*"((?:\\\\.|[^"\\\\])*)"\s*,\s*"screen_name"\s*:', timeline)
    account_name = next((name for name in screen_names if name.casefold() == handle.casefold()), handle)
    page_name = _x_json_unescape(page_names[0]) if page_names else account_name
    seen_ids: set[str] = set()
    for block in blocks:
        text_match = re.search(r'full_text[\\]*":[\\]*"((?:\\.|[^"\\])*)', block, re.DOTALL)
        if not text_match:
            continue
        entry_match = re.search(r'entry_id.{0,100}?tweet-(\d+)', block)
        if not entry_match:
            entry_match = re.search(r'"(?:rest_id|id_str)"\s*:\s*"?(\d+)', block)
        if not entry_match:
            entry_match = re.search(r'"id"\s*:\s*"?(\d{15,})', block)
        if not entry_match:
            continue
        status_id = entry_match.group(1)
        if status_id in seen_ids:
            continue
        seen_ids.add(status_id)
        chunk = block
        body = _x_json_unescape(text_match.group(1)).strip()
        # Long posts (over 280 characters): full_text is cut short; the whole text is in note_tweet
        note_match = re.search(r'NoteTweet[\\]*".{0,1500}?[\\]*"text[\\]*":[\\]*"((?:\\.|[^"\\])*)', block, re.DOTALL)
        if note_match:
            note_text = _x_json_unescape(note_match.group(1)).strip()
            if len(note_text) > len(re.sub(r"\s*https?://t\.co/\S+\s*$", "", body)):
                body = note_text
        body = re.sub(r"(?:\\\\[nrt])+$", "", body).rstrip()
        if not body or "\ufffd" in body or body.endswith("\\\\"):
            continue
        if is_gusholder_roundup(body):
            continue
        # X flags adult and violent media alike; violent news (cinayet, saldırı...) is still allowed,
        # but a flagged post is skipped when X marks it adult or the text has no crime words
        if is_adult(body):
            continue
        if re.search(r'adult_content[\\]*":\s*true', block):
            continue
        if re.search(r'possibly_sensitive[\\]*":\s*true', block):
            folded = unicodedata.normalize("NFC", body).casefold()
            if not any(_contains_news_term(folded, word) for word in URGENT_WORDS + ("saldırı", "vuruldu", "kavga", "kaza", "savaş", "patlama")):
                continue
        canonical = f"https://x.com/{handle}/status/{status_id}"
        links = re.findall(r'https?://t\.co/[A-Za-z0-9]+', body)
        expanded = re.findall(r'"expanded_url":"(https?://[^"\\]+)"', chunk)
        article_link = _x_json_unescape(expanded[0]) if expanded else canonical
        urls = re.findall(r'https?://[^\s<>]+', body)
        title_text = body
        for link in urls:
            title_text = title_text.replace(link, " ")
        title_text = re.sub(r"\s+", " ", title_text).strip(" -–|\n")
        title_text = title_text.rstrip("\\ ")
        if not title_text:
            title_text = "X paylaşımı"
        video_url = None
        video_match = re.search(r'video_info[\\]*":[\\]*\{.*?variants[\\]*":[\\]*\[(.*?)\]', chunk, re.DOTALL)
        if video_match:
            variants = re.findall(r'bitrate[\\]*":(\d+),[\\]*"content_type[\\]*":[\\]*"video/mp4[\\]*",[\\]*"url[\\]*":[\\]*"(https?://[^"\\]+)', video_match.group(1))
            if variants:
                variants.sort(key=lambda item: int(item[0]))
                video_url = _x_json_unescape(variants[-1][1])
        published = None
        created_ms = re.search(r'created_at_ms[\\]*":(\d+)', block)
        if created_ms:
            published = dt.datetime.fromtimestamp(int(created_ms.group(1)) / 1000, tz=dt.timezone.utc)
        else:
            created = re.search(r'"created_at":"([^"]+)"', chunk)
            if created:
                try:
                    published = dt.datetime.strptime(_x_json_unescape(created.group(1)), "%a %b %d %H:%M:%S %z %Y").astimezone(dt.timezone.utc)
                except ValueError:
                    pass
        views = re.search(r'views[\\]*":\{[\\]*"count[\\]*":"?(\d+)', block)
        summary = f"{body} {' '.join(links)}".strip()
        entry = {"title": title_text, "link": article_link if article_link != canonical else canonical, "summary": summary}
        story = make_story(entry, source)
        if not story:
            continue
        story.link = canonical
        story.title = title_text
        story.summary = body[:2000]
        story.published = published
        story.video_url = video_url
        story.image_url = None
        story.page_name = page_name
        if video_url:
            story.score += 180
        if views:
            view_count = int(views.group(1))
            story.views = view_count
            story.score += min(150, int(view_count ** 0.5))
        if not published:
            # Do not treat an undated X post as fresh; stale media can be mismatched.
            continue
        age_hours = max(0, (dt.datetime.now(dt.timezone.utc) - published).total_seconds() / 3600)
        if age_hours > MAX_X_AGE_HOURS:
            continue
        story.score += max(0, 48 - int(age_hours))
        found.append(story)
    return found


def parse_published(entry: dict) -> dt.datetime | None:
    published = _parse_published_raw(entry)
    # Some Turkish feeds label local (UTC+3) times as GMT, so items look up to 3 hours in the future.
    if published and published > dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10):
        published -= dt.timedelta(hours=3)
    return published


def _parse_published_raw(entry: dict) -> dt.datetime | None:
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


def find_image(entry: dict) -> str | None:
    primary: list[str] = []
    fallback: list[str] = []
    for key in ("media_thumbnail", "image", "images"):
        value = entry.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    value_url = item.get("url") or item.get("href") or ""
                    (primary if key in ("image", "images") else fallback).append(value_url)
                elif isinstance(item, str):
                    (primary if key in ("image", "images") else fallback).append(item)
        elif isinstance(value, dict):
            (primary if key in ("image", "images") else fallback).append(value.get("url") or value.get("href") or "")
        elif isinstance(value, str):
            (primary if key in ("image", "images") else fallback).append(value)
    for item in (entry.get("media_content", []) or []) + (entry.get("links", []) or []) + (entry.get("enclosures", []) or []):
        mime = (item.get("type") or item.get("medium") or "").lower()
        href = item.get("href") or item.get("url")
        if href and (mime.startswith("image/") or mime == "image"):
            (primary if mime.startswith("image/") else fallback).append(href)
    for key in ("summary", "description", "content"):
        value = entry.get(key, "")
        if isinstance(value, list):
            value = " ".join(str(item.get("value", "")) for item in value if isinstance(item, dict))
        for raw_url in re.findall(r"<img\b[^>]*?src\s*=\s*['\"]([^'\"]+)", str(value), re.IGNORECASE):
            primary.append(html.unescape(raw_url))
    for thumbnail in entry.get("media_thumbnail", []) or []:
        if isinstance(thumbnail, dict):
            fallback.append(thumbnail.get("url") or thumbnail.get("href") or "")
    base_url = str(entry.get("link", ""))
    for candidate in primary + fallback:
        if candidate:
            resolved = urljoin(base_url, candidate)
            if urlparse(resolved).scheme in {"http", "https"}:
                return resolved
    return None


def _page_head(article_url: str) -> str | None:
    """The article page's <head> HTML, or None when it cannot be fetched."""
    try:
        response = requests.get(article_url, headers={"User-Agent": "Mozilla/5.0 (compatible; WahaNewsStatusBot/1.0)"}, timeout=(10, 20), stream=True)
        try:
            response.raise_for_status()
            if "html" not in response.headers.get("Content-Type", "text/html").lower():
                return None
            head = b""
            for chunk in response.iter_content(64 * 1024):
                head += chunk
                if len(head) >= 600 * 1024 or b"</head>" in head.lower():
                    break
        finally:
            response.close()
    except Exception:
        return None
    return _decode_html(head, response.headers.get("Content-Type", ""))


def page_description(article_url: str) -> str:
    """The article page's own summary (og:description / description), or ''."""
    text = _page_head(article_url)
    if not text:
        return ""
    for meta in re.findall(r"<meta\b[^>]*>", text, re.IGNORECASE):
        if not re.search(r"""(?:property|name)\s*=\s*["'](?:og:description|twitter:description|description)["']""", meta, re.IGNORECASE):
            continue
        found = re.search(r"""content\s*=\s*"([^"]+)"|content\s*=\s*'([^']+)'""", meta, re.IGNORECASE)
        if found:
            return fix_text(found.group(1) or found.group(2)).strip()
    return ""


STORY_DETAILS_MAX_CHARS = 450   # aim for a few full sentences
STORY_DETAILS_HARD_MAX = 700    # a single long first sentence may run up to this, never cut mid-sentence

_JUNK_PARAGRAPH = re.compile(r"çerez|cookie|abone ol|tüm hakları|copyright|©|reklam|giriş yap|üye ol|bizi takip|whatsapp kanal|google news|haberin devamı|ilgili haber", re.IGNORECASE)


# "7." (7. kat), "Dr.", "No." look like a full stop but the sentence goes on (user, 2026-12-23: "Yurdun 7." was posted cut)
_NOT_AN_END_RE = re.compile(r"(?:^|[\s(])(?:\d{1,3}|Dr|Prof|Doç|Av|Op|Uzm|Yrd|Öğr|Sn|No|Mah|Cad|Sok|Sk|Blv|Apt|Alb|Yb|Bnb|Yzb|Ütğm|Tğm|Astsb|Uzm|Çvş|Onb|vb|vs|bkz)\.$", re.IGNORECASE)


def _sentence_complete(sentence: str) -> bool:
    """Ends like a finished sentence, not a feed's "..." cut-off."""
    tail = sentence.rstrip(" \"'”’»)")
    if not tail or tail.endswith(("...", "…", "[…]", "[...]")):
        return False
    return tail[-1] in ".!?" and not _NOT_AN_END_RE.search(tail)


def complete_sentences(text: str, limit: int = STORY_DETAILS_MAX_CHARS, hard_max: int = STORY_DETAILS_HARD_MAX) -> str:
    """Whole sentences only, up to about `limit` characters; never stops mid-sentence."""
    text = re.sub(r"\s+", " ", text).strip()
    sentences = [part.strip() for part in re.split(r"(?:(?<=[.!?])|(?<=[.!?][\"'”’»)]))\s+(?=[\"'“‘«(A-ZÇĞİÖŞÜ0-9])", text) if part.strip()]
    joined: list[str] = []
    for part in sentences:  # "7." + "Cadde'de ..." is one sentence
        if joined and _NOT_AN_END_RE.search(joined[-1]):
            joined[-1] += " " + part
        else:
            joined.append(part)
    sentences = joined
    # Drop a trailing fragment the feed cut off ("...", or no closing punctuation)
    while sentences and not _sentence_complete(sentences[-1]):
        sentences.pop()
    picked: list[str] = []
    for sentence in sentences:
        candidate = " ".join(picked + [sentence])
        if len(candidate) <= limit:
            picked.append(sentence)
        elif not picked and len(sentence) <= hard_max:
            picked.append(sentence)  # one long first sentence is kept whole
            break
        else:
            break
    return " ".join(picked)


def page_paragraphs(article_url: str, max_bytes: int = 900 * 1024) -> str:
    """The first real paragraphs of the article body, for feeds and pages without a usable summary."""
    try:
        response = requests.get(article_url, headers={"User-Agent": "Mozilla/5.0 (compatible; WahaNewsStatusBot/1.0)"}, timeout=(10, 20), stream=True)
        try:
            response.raise_for_status()
            if "html" not in response.headers.get("Content-Type", "text/html").lower():
                return ""
            raw = b""
            for chunk in response.iter_content(64 * 1024):
                raw += chunk
                if len(raw) >= max_bytes:
                    break
        finally:
            response.close()
    except Exception:
        return ""
    page = _decode_html(raw, response.headers.get("Content-Type", ""))
    page = re.sub(r"(?is)<(script|style|noscript|nav|footer|header|aside|form)\b.*?</\1>", " ", page)
    paragraphs = []
    for block in re.findall(r"(?is)<p\b[^>]*>(.*?)</p>", page):
        text = re.sub(r"\s+", " ", fix_text(re.sub(r"<[^>]*>", " ", block))).strip()
        if len(text) >= 60 and not _JUNK_PARAGRAPH.search(text):
            paragraphs.append(text)
        if len(" ".join(paragraphs)) > STORY_DETAILS_HARD_MAX:
            break
    return " ".join(paragraphs)


TR_PROVINCES = ("Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Aksaray", "Amasya", "Ankara", "Antalya", "Ardahan", "Artvin",
                "Aydın", "Balıkesir", "Bartın", "Batman", "Bayburt", "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa",
                "Çanakkale", "Çankırı", "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne", "Elazığ", "Erzincan", "Erzurum",
                "Eskişehir", "Gaziantep", "Giresun", "Gümüşhane", "Hakkari", "Hatay", "Iğdır", "Isparta", "İstanbul", "İzmir",
                "Kahramanmaraş", "Karabük", "Karaman", "Kars", "Kastamonu", "Kayseri", "Kilis", "Kırıkkale", "Kırklareli",
                "Kırşehir", "Kocaeli", "Konya", "Kütahya", "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş", "Nevşehir",
                "Niğde", "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun", "Şanlıurfa", "Siirt", "Sinop", "Sivas", "Şırnak",
                "Tekirdağ", "Tokat", "Trabzon", "Tunceli", "Uşak", "Van", "Yalova", "Yozgat", "Zonguldak")
# Province names that are also ordinary words (army, slap, van...) only count with a suffix: "Ordu'da", "Tokat ilinde"
_AMBIGUOUS_PROVINCES = {"Ordu", "Tokat", "Van", "Batman", "Muş", "Kars", "Kilis", "Bolu", "Sinop", "Rize", "Uşak", "Siirt"}
_PROVINCE_ALIASES = {"Afyon": "Afyonkarahisar", "Maraş": "Kahramanmaraş", "Urfa": "Şanlıurfa", "Antep": "Gaziantep", "İzmit": "Kocaeli"}


def story_cities(story: Story, extra_text: str = "") -> list[str]:
    """Turkish provinces named in the story, in order of first mention (at most two)."""
    text = f"{story.title} {extra_text} {story.summary}"
    found: list[tuple[int, str]] = []
    names = [(name, name) for name in TR_PROVINCES] + list(_PROVINCE_ALIASES.items())
    for written, province in names:
        if province in _AMBIGUOUS_PROVINCES:
            pattern = r"(?<!\w)" + re.escape(written) + r"(?:['’]\w+|\s+il(?:i|inde|inin)\b)"
        else:
            pattern = r"(?<!\w)" + re.escape(written) + r"(?:['’]\w+|\b)"
        match = re.search(pattern, text)
        if match and all(province != existing for _, existing in found):
            found.append((match.start(), province))
    return [province for _, province in sorted(found)][:2]


# User's rule (2026-12-19): news that happened abroad names its country ("yabanci ulkede ise ulkeyi yaz").
# Country names (Turkish) and well-known foreign cities/states -> country. Matched only as whole words,
# optionally with a Turkish suffix ("Japonya'da", "Londra'daki").
FOREIGN_PLACES = {
    "ABD": "ABD", "Amerika Birleşik Devletleri": "ABD", "Amerika": "ABD", "New York": "ABD", "Los Angeles": "ABD", "Kaliforniya": "ABD",
    "Teksas": "ABD", "Florida": "ABD", "Chicago": "ABD", "Washington": "ABD", "Las Vegas": "ABD", "Miami": "ABD", "San Francisco": "ABD",
    "İngiltere": "İngiltere", "Birleşik Krallık": "İngiltere", "Londra": "İngiltere", "Manchester": "İngiltere", "İskoçya": "İskoçya",
    "Galler": "Galler", "İrlanda": "İrlanda", "Almanya": "Almanya", "Berlin": "Almanya", "Münih": "Almanya", "Hamburg": "Almanya",
    "Köln": "Almanya", "Frankfurt": "Almanya", "Fransa": "Fransa", "Paris": "Fransa", "Marsilya": "Fransa", "Lyon": "Fransa",
    "İtalya": "İtalya", "Roma": "İtalya", "Milano": "İtalya", "Napoli": "İtalya", "İspanya": "İspanya", "Madrid": "İspanya",
    "Barselona": "İspanya", "Portekiz": "Portekiz", "Lizbon": "Portekiz", "Hollanda": "Hollanda", "Amsterdam": "Hollanda",
    "Belçika": "Belçika", "Brüksel": "Belçika", "İsviçre": "İsviçre", "Avusturya": "Avusturya", "Viyana": "Avusturya",
    "İsveç": "İsveç", "Norveç": "Norveç", "Danimarka": "Danimarka", "Finlandiya": "Finlandiya", "Polonya": "Polonya",
    "Çekya": "Çekya", "Macaristan": "Macaristan", "Romanya": "Romanya", "Bulgaristan": "Bulgaristan", "Yunanistan": "Yunanistan",
    "Atina": "Yunanistan", "Sırbistan": "Sırbistan", "Bosna Hersek": "Bosna Hersek", "Hırvatistan": "Hırvatistan", "Arnavutluk": "Arnavutluk",
    "Kosova": "Kosova", "Ukrayna": "Ukrayna", "Kiev": "Ukrayna", "Rusya": "Rusya", "Moskova": "Rusya", "Belarus": "Belarus",
    "Gürcistan": "Gürcistan", "Azerbaycan": "Azerbaycan", "Bakü": "Azerbaycan", "Ermenistan": "Ermenistan", "İran": "İran",
    "Tahran": "İran", "Irak": "Irak", "Bağdat": "Irak", "Suriye": "Suriye", "Şam": "Suriye", "Halep": "Suriye", "Lübnan": "Lübnan",
    "Beyrut": "Lübnan", "İsrail": "İsrail", "Tel Aviv": "İsrail", "Filistin": "Filistin", "Gazze": "Filistin", "Batı Şeria": "Filistin",
    "Ürdün": "Ürdün", "Suudi Arabistan": "Suudi Arabistan", "Mekke": "Suudi Arabistan", "Medine": "Suudi Arabistan", "Riyad": "Suudi Arabistan",
    "Katar": "Katar", "Doha": "Katar", "Birleşik Arap Emirlikleri": "BAE", "BAE": "BAE", "Dubai": "BAE", "Abu Dabi": "BAE", "Kuveyt": "Kuveyt",
    "Yemen": "Yemen", "Umman": "Umman", "Mısır": "Mısır", "Kahire": "Mısır", "Libya": "Libya", "Tunus": "Tunus", "Cezayir": "Cezayir",
    "Fas": "Fas", "Sudan": "Sudan", "Etiyopya": "Etiyopya", "Somali": "Somali", "Kenya": "Kenya", "Nijerya": "Nijerya",
    "Güney Afrika": "Güney Afrika", "Afganistan": "Afganistan", "Pakistan": "Pakistan", "Hindistan": "Hindistan", "Yeni Delhi": "Hindistan",
    "Bangladeş": "Bangladeş", "Çin": "Çin", "Pekin": "Çin", "Şangay": "Çin", "Hong Kong": "Çin", "Tayvan": "Tayvan", "Japonya": "Japonya",
    "Tokyo": "Japonya", "Osaka": "Japonya", "Güney Kore": "Güney Kore", "Seul": "Güney Kore", "Kuzey Kore": "Kuzey Kore", "Endonezya": "Endonezya",
    "Malezya": "Malezya", "Tayland": "Tayland", "Bangkok": "Tayland", "Vietnam": "Vietnam", "Filipinler": "Filipinler", "Singapur": "Singapur",
    "Avustralya": "Avustralya", "Sidney": "Avustralya", "Yeni Zelanda": "Yeni Zelanda", "Kanada": "Kanada", "Toronto": "Kanada",
    "Meksika": "Meksika", "Brezilya": "Brezilya", "Rio de Janeiro": "Brezilya", "Arjantin": "Arjantin", "Buenos Aires": "Arjantin",
    "Kolombiya": "Kolombiya", "Şili": "Şili", "Peru": "Peru", "Venezuela": "Venezuela", "Küba": "Küba", "KKTC": "KKTC",
    "Kıbrıs": "Kıbrıs", "Kazakistan": "Kazakistan", "Özbekistan": "Özbekistan", "Türkmenistan": "Türkmenistan", "Kırgızistan": "Kırgızistan",
}
# Words that are also ordinary Turkish words count only with a suffix (Fas'ta, Şam'da, Roma'da, Çin'de ...)
_AMBIGUOUS_FOREIGN = {"Fas", "Şam", "Roma", "Çin", "Peru", "Galler", "Amerika", "Medine", "Lyon", "Doha"}


def story_country(story: Story, extra_text: str = "") -> str:
    """The foreign country the story happened in, when the story names one (first mention)."""
    text = f"{story.title} {extra_text} {story.summary}"
    best: tuple[int, str] | None = None
    for written, country in sorted(FOREIGN_PLACES.items(), key=lambda kv: -len(kv[0])):
        if written in _AMBIGUOUS_FOREIGN:
            pattern = r"(?<!\w)" + re.escape(written) + r"['’]\w+"
        else:
            pattern = r"(?<!\w)" + re.escape(written) + r"(?:['’]\w+|\b)"
        match = re.search(pattern, text)
        if match and (best is None or match.start() < best[0]):
            best = (match.start(), country)
    return best[1] if best else ""


def story_details(story: Story) -> str:
    """A few whole sentences about the story for the caption, so a headline is not posted alone."""
    if story.source.startswith(SOCIAL_PREFIXES):
        return ""  # the tweet text is already the title
    title_clean = re.sub(r"\s+", " ", story.title).strip()
    title_words = set(re.findall(r"\w+", title_clean.casefold()))

    def useful(text: str) -> str:
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", text or ""))).strip()
        # A summary that starts by repeating the headline: keep only what follows
        if title_clean and text.casefold().startswith(title_clean.rstrip(". ").casefold()):
            text = text[len(title_clean.rstrip(". ")):].lstrip(" .:-–—")
        text = complete_sentences(text)
        words = re.findall(r"\w+", text.casefold())
        # Too short, or only repeats the headline
        if len(text) < 40 or (words and sum(word in title_words for word in words) / len(words) > 0.8):
            return ""
        return text

    first = useful(story.summary)
    plain = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", story.summary or ""))).strip()
    if first and _sentence_complete(plain) and len(first) >= 120:
        return first
    # The feed cut its summary short (or it says very little): the page itself usually has the whole text
    second = useful(page_description(story.link))
    best = max(first, second, key=len)
    if len(best) < 120:
        best = max(best, useful(page_paragraphs(story.link)), key=len)
    return best


def page_image(article_url: str) -> str | None:
    """The article page's own share photo (og:image / twitter:image), for feeds that send no image."""
    text = _page_head(article_url)
    if not text:
        return None
    for meta in re.findall(r"<meta\b[^>]*>", text, re.IGNORECASE):
        if not re.search(r"""(?:property|name)\s*=\s*["'](?:og:image(?::secure_url)?|twitter:image(?::src)?)["']""", meta, re.IGNORECASE):
            continue
        found = re.search(r"""content\s*=\s*["']([^"']+)["']""", meta, re.IGNORECASE)
        if not found:
            continue
        url = urljoin(article_url, html.unescape(found.group(1).strip()))
        # Site logos and placeholders are not news photos
        if urlparse(url).scheme in {"http", "https"} and not re.search(r"logo|default|placeholder|noimage|no-image", url, re.IGNORECASE):
            return url
    return None


def download_image_bytes(image_url: str, max_bytes: int = 12 * 1024 * 1024) -> tuple[bytes, str]:
    try:
        response = requests.get(image_url, headers={"User-Agent": USER_AGENT}, timeout=(15, 45), stream=True)
    except requests.RequestException as exc:
        raise ValueError(f"news image could not be downloaded ({type(exc).__name__})") from exc
    try:
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "image/jpeg").split(";", 1)[0].lower()
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError(f"unsupported news image type: {content_type}")
        chunks = []
        size = 0
        for chunk in response.iter_content(256 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > max_bytes:
                raise ValueError("news image exceeds the in-memory size limit")
            chunks.append(chunk)
        if not chunks:
            raise ValueError("news image is empty")
        return b"".join(chunks), content_type
    finally:
        response.close()


def image_quality_score(image_url: str) -> float:
    """Higher for larger, less compressed images; 0 when the image cannot be used."""
    try:
        data, _ = download_image_bytes(image_url)
    except Exception:
        return 0.0
    try:
        from io import BytesIO
        from PIL import Image
        with Image.open(BytesIO(data)) as image:
            width, height = image.size
    except Exception:
        return float(len(data)) / 1_000_000  # Pillow missing or unreadable: file size only
    if width < 300 or height < 200:
        return 0.1
    pixels = width * height
    score = min(pixels, 2_500_000)
    # Bytes per pixel: heavily compressed (blocky, blurry) images score lower
    detail = min((len(data) / pixels) / 0.25, 1.0)
    score *= 0.5 + detail / 2
    ratio = width / height
    if ratio > 3 or ratio < 0.33:  # banners and strips
        score *= 0.3
    return score


def best_image_story(lead: Story, pool: list[Story]) -> Story:
    """Among stories about the same event as `lead`, the one with the best image."""
    if lead.video_url or not lead.image_url:
        return lead
    group = [lead] + [story for story in pool if story is not lead and story.image_url and not story.video_url and same_event(lead.title, story.title)]
    if len(group) == 1:
        return lead
    scored = [(image_quality_score(story.image_url), story) for story in group[:6]]
    best_score, best = max(scored, key=lambda pair: (pair[0], pair[1].score))
    if best is not lead:
        log(f"same event from {len(group)} outlets; using the best image: source={best.source} (image score {best_score:.0f})")
    return best


def find_image_from_x_tweet(tweet_block: str, tweet_url: str) -> str | None:
    candidates = re.findall(r"(?:media_url_https|media_url)[\\]*\":[\\]*\"(https?://[^\"\\]+)\"", tweet_block)
    for candidate in candidates:
        if candidate.lower().split("?", 1)[0].endswith((".jpg", ".jpeg", ".png", ".webp")):
            return candidate
    photo = re.search(r"expanded_url[\\]*\":[\\]*\"(https?://[^\"\\]+/photo/\\d+)", tweet_block)
    if photo:
        return photo.group(1) + "?format=jpg&name=large"
    return None


def find_video(entry: dict) -> str | None:
    links = []
    for item in (entry.get("enclosures", []) or []) + (entry.get("media_content", []) or []) + (entry.get("links", []) or []):
        links.append((item.get("href") or item.get("url"), item.get("type", "")))
    for link, mime in links:
        if link and (str(mime).lower().startswith("video/") or urlparse(link).path.lower().endswith((".mp4", ".m4v"))):
            return link
    return None


# Evergreen SEO pages ("deprem mi oldu?", "maç hangi kanalda?") that sites republish daily
CLICKBAIT_PATTERNS = re.compile(
    r"deprem mi oldu|az önce deprem|son depremler|nerede oldu|kaç şiddetinde"
    r"|ne zaman|saat kaçta|hangi kanalda|canlı izle|şifresiz izle|nasıl yapılır|kimdir|nedir|ne demek"
    r"|namaz vakti|ezan vakti|hava durumu|altın fiyatları|döviz kuru|dolar kuru|euro kuru|burç yorumları|bugün hangi gün"
    r"|tatil mi|okullar tatil|resmi tatil|kar tatili"
)


# Many people watch the Status, so sexual or nude content is never posted
ADULT_PATTERNS = re.compile(
    r"\+18|18\+|\bnsfw\b|\bseks(?!en)|sex\b|sexy|porno|porn\b|erotik|müstehcen|çıplak|cinsel|onlyfans|striptiz|"
    r"iç çamaşır|bikini|mayolu|frikik|dekolte|göğüs dekolte|tecavüz|istismar|taciz|fuhuş|eskort|genelev|"
    r"öpüşme|sevişme|yatak sahnesi|cinsel içerik|uygunsuz görüntü|skandal görüntü|nude|naked|topless"
)


def is_adult(text: str) -> bool:
    return bool(ADULT_PATTERNS.search(unicodedata.normalize("NFC", text).casefold()))


def is_clickbait(title: str) -> bool:
    folded = title.casefold()
    # Two or more questions in one title is the usual shape of these pages
    return bool(CLICKBAIT_PATTERNS.search(folded)) or folded.count("?") >= 2


def make_story(entry: dict, source: str) -> Story | None:
    title = html.unescape(re.sub(r"<[^>]*>", " ", str(entry.get("title", "")))).strip()
    link = str(entry.get("link", "")).strip()
    if not title or not link:
        return None
    if is_clickbait(title):
        return None
    if is_adult(f"{title} {entry.get('summary', entry.get('description', ''))}"):
        return None
    title = fix_text(title)
    summary = fix_text(re.sub(r"<[^>]*>", " ", str(entry.get("summary", entry.get("description", "")))))
    text = unicodedata.normalize("NFC", f"{title} {summary}").casefold()
    video = find_video(entry)
    score = 0
    urgent = any(_contains_news_term(text, w) for w in URGENT_WORDS)
    if urgent:
        score += 300
    if video:
        score += 180
    elif any(_contains_news_term(text, w) for w in VIDEO_WORDS):
        score += 30
    if any(_contains_news_term(text, w) for w in FUNNY_WORDS):
        score += 220
    if any(_contains_news_term(text, w) for w in VIRAL_WORDS):
        score += 180
    if urgent and video:
        score += 180
    if urgent and any(_contains_news_term(text, w) for w in ("saldırı", "vuruldu", "öldürüldü", "cinayet", "bıçaklandı")):
        score += 140
    if urlparse(link).hostname and urlparse(link).hostname.endswith("x.com"):
        score += 10
    published = parse_published(entry)
    if published:
        age_h = max(0, (dt.datetime.now(dt.timezone.utc) - published).total_seconds() / 3600)
        story_probe = Story(title, link, source, published, summary, video, score)
        max_age_hours = story_age_limit_minutes(story_probe) / 60
        if age_h > max_age_hours:
            return None
        score += max(0, int((max_age_hours - age_h) * 2))
    else:
        score += 5
    story = Story(title[:240], link, source, published, summary[:800], video, score, image_url=find_image(entry))
    if is_gusholder_roundup(f"{story.title} {story.summary}"):
        return None
    return story


def fetch_instagram_profile(profile_url: str, source: str) -> list[Story]:
    """Instagram profile posts through the PC's logged-in reader service (user's rule 2026-12-19: Instagram news pages).
    Uses IG_READER_URL, else X_PROXY_URL (same x-okuyucu service, path /ig/<user>). Without a reader: nothing."""
    reader = (os.getenv("IG_READER_URL") or os.getenv("X_PROXY_URL") or "").rstrip("/")
    if not reader:
        return []
    user = urlparse(profile_url).path.strip("/").split("/")[0]
    # 2026-12-20: okuyucu sayfalari tek tek acar; ayni anda 12 istek gelince cogu zaman asimina dusuyordu -> sirayla
    with IG_SLOTS:
        response = requests.get(f"{reader}/ig/{user}", headers={"X-Api-Key": os.getenv("WAHA_API_KEY", "")}, timeout=90)
    response.raise_for_status()
    found: list[Story] = []
    for post in response.json():
        body = fix_text((post.get("metin") or "").strip())
        if not body or is_adult(body):
            continue
        kod = str(post["kod"])
        # Stories (2026-12-19 user: "hikayelerdeki paylasimlar da haber"): linked as the profile's story page
        link = f"https://www.instagram.com/stories/{user}/{kod.removeprefix('hikaye-')}/" if kod.startswith("hikaye-") else f"https://www.instagram.com/p/{kod}/"
        title_text = re.sub(r"\s+", " ", re.sub(r"https?://\S+", " ", body)).strip(" -–|") or "Instagram paylaşımı"
        story = make_story({"title": title_text, "link": link, "summary": body}, source)
        if not story:
            continue
        story.link = link
        story.title = title_text
        story.summary = body[:2000]
        story.published = dt.datetime.fromtimestamp(int(post["zaman"]), tz=dt.timezone.utc) if post.get("zaman") else None
        story.video_url = post.get("video")
        story.image_url = post.get("resim")
        story.page_name = post.get("ad") or user
        found.append(story)
    return found


def fetch_feed(feed_url: str) -> list[Story]:
    resolved, source = resolve_source(feed_url)
    try:
        if source.startswith("instagram.com/"):
            try:
                return fetch_instagram_profile(resolved, source)
            except (requests.RequestException, ValueError) as exc:
                log(f"Instagram page unavailable: {source} ({type(exc).__name__})")
                return []
        if urlparse(resolved).hostname and urlparse(resolved).hostname.lower() in {"x.com", "www.x.com", "twitter.com", "www.twitter.com"}:
            try:
                return fetch_x_profile(resolved, source)
            except requests.RequestException as exc:
                log(f"X page unavailable: {source} ({type(exc).__name__})")
                return []
        response = requests.get(resolved, headers={"User-Agent": USER_AGENT, "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"}, timeout=18)
        response.raise_for_status()
        parsed = feedparser.parse(response.content)
        if parsed.bozo and not parsed.entries:
            log(f"feed parse failed: {source}")
            return []
        results = []
        feed_title = str(parsed.feed.get("title", "")).strip()
        if feed_title:
            source = html.unescape(feed_title)[:100]
            # Some feeds name themselves as a domain in odd case ("aksam.COM.TR"); show it as "aksam.com.tr".
            if " " not in source and "." in source:
                source = source.lower()
        for entry in parsed.entries[:20]:
            story = make_story(entry, source)
            if story:
                results.append(story)
        return results
    except Exception as exc:
        log(f"feed unavailable: {source} ({type(exc).__name__})")
        return []


MAX_VIDEO_PARTS = int(os.getenv("MAX_VIDEO_PARTS", "5"))


def prepare_status_video_parts(video_url: str) -> list[str]:
    """Download a source clip and cut it into WhatsApp-compatible MP4 parts of at most 90 seconds,
    in order (0-90, 90-180, ...), so a long video is posted whole as consecutive Statuses."""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RuntimeError("ffmpeg and ffprobe are required to split Status videos")
    response = requests.get(video_url, headers={"User-Agent": USER_AGENT}, timeout=(20, 90), stream=True)
    response.raise_for_status()
    with tempfile.TemporaryDirectory(prefix="waha-status-") as directory:
        source = os.path.join(directory, "source-video")
        size = 0
        with open(source, "wb") as output_file:
            for chunk in response.iter_content(1024 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > 250 * 1024 * 1024:
                    raise ValueError("source video exceeds the safe download limit")
                output_file.write(chunk)
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", source],
            check=True, capture_output=True, text=True, timeout=30,
        )
        duration = float(probe.stdout.strip())
        if duration <= 0:
            raise ValueError("video duration is missing")
        part_count = max(1, int((duration - 0.5) // MAX_STATUS_VIDEO_SECONDS) + 1)
        if part_count > MAX_VIDEO_PARTS:
            # Too long for consecutive Statuses; skip rather than post a cut-off video
            raise ValueError(f"video too long to post whole ({duration:.0f}s needs {part_count} parts, limit {MAX_VIDEO_PARTS})")
        parts = []
        for index in range(part_count):
            output = os.path.join(directory, f"status-{index}.mp4")
            start = index * MAX_STATUS_VIDEO_SECONDS
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(start), "-i", source,
                 "-t", str(MAX_STATUS_VIDEO_SECONDS), "-map", "0:v:0", "-map", "0:a?",
                 "-vf", "scale=min(1280\\,iw):-2", "-c:v", "libx264", "-preset", "veryfast",
                 "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                 "-movflags", "+faststart", output],
                check=True, capture_output=True, timeout=240,
            )
            with open(output, "rb") as video_file:
                parts.append("data:video/mp4;base64," + base64.b64encode(video_file.read()).decode("ascii"))
        log(f"video prepared; source_seconds={duration:.1f}; parts={part_count}; temp_files_cleaned=true")
        return parts


def prepare_status_video(video_url: str) -> str:
    """Download a source clip and make a WhatsApp-compatible MP4 no longer than 90 seconds."""
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise RuntimeError("ffmpeg and ffprobe are required to safely trim Status videos")
    response = requests.get(video_url, headers={"User-Agent": USER_AGENT}, timeout=(20, 90), stream=True)
    response.raise_for_status()
    with tempfile.TemporaryDirectory(prefix="waha-status-") as directory:
        source = os.path.join(directory, "source-video")
        output = os.path.join(directory, "status.mp4")
        size = 0
        with open(source, "wb") as output_file:
            for chunk in response.iter_content(1024 * 1024):
                if not chunk:
                    continue
                size += len(chunk)
                if size > 250 * 1024 * 1024:
                    raise ValueError("source video exceeds the safe download limit")
                output_file.write(chunk)
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", source],
            check=True, capture_output=True, text=True, timeout=30,
        )
        duration = float(probe.stdout.strip())
        if duration <= 0:
            raise ValueError("video duration is missing")
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", source,
             "-t", str(MAX_STATUS_VIDEO_SECONDS), "-map", "0:v:0", "-map", "0:a?",
             "-vf", "scale=min(1280\\,iw):-2", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "23", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
             "-movflags", "+faststart", output],
            check=True, capture_output=True, timeout=180,
        )
        with open(output, "rb") as video_file:
            encoded = base64.b64encode(video_file.read()).decode("ascii")
        log(f"video prepared; source_seconds={duration:.1f}; status_seconds={min(duration, MAX_STATUS_VIDEO_SECONDS):.1f}; temp_files_cleaned=true")
        return "data:video/mp4;base64," + encoded


def headers() -> dict[str, str]:
    key = os.getenv("WAHA_API_KEY", "")
    if not key:
        raise RuntimeError("WAHA_API_KEY is not configured")
    return {"X-Api-Key": key, "Accept": "application/json", "Content-Type": "application/json"}


def ensure_session(session: str, h: dict[str, str]) -> None:
    try:
        response = requests.get(f"{WAHA_URL}/api/sessions/{session}", headers=h, timeout=20)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise RuntimeError(f"WAHA session check failed ({type(exc).__name__})") from exc
    if data.get("status") != "WORKING":
        raise RuntimeError(f"WAHA session state is {data.get('status')}; expected WORKING")
    if (data.get("engine") or {}).get("engine") != "GOWS":
        raise RuntimeError("Configured WAHA session is not using GOWS")


def story_fingerprint(story: Story) -> str:
    """Normalize a headline so syndications/alternate links for one event dedupe together."""
    text = unicodedata.normalize("NFKC", f"{story.title} {story.summary}").casefold()
    text = re.sub(r"https?://\S+", " ", text)
    tokens = re.findall(r"[^\W_]+", text, re.UNICODE)
    stop_words = {"son", "dakika", "gündem", "video", "özel", "açıklama", "haberi", "haber", "paylaşım"}
    useful = [token for token in tokens if token not in stop_words and len(token) > 1]
    return " ".join(useful[:24])


def headline_similarity(left: str, right: str) -> float:
    stop = {"son", "dakika", "gündem", "video", "özel", "açıklama", "haberi", "haber", "paylaşım", "ile", "için", "ve", "bir"}
    left_tokens = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", left).casefold(), re.UNICODE)) - stop
    right_tokens = set(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", right).casefold(), re.UNICODE)) - stop
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / min(len(left_tokens), len(right_tokens))


SAME_EVENT_STOP_WORDS = {"son", "dakika", "yeni", "güncel", "gelişme", "açıklama", "olay", "haber", "haberi", "video", "görüntü", "paylaşım", "sonrası", "bugün", "ile", "için", "bir", "olan", "oldu", "sonra", "önce", "gibi"}


def _event_stems(text: str) -> set[str]:
    # First five letters of each word, so Turkish suffixes do not hide a match
    # ("patlama"/"patlamada", "istasyonu"/"istasyonunda").
    tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold(), re.UNICODE)
    return {token[:5] for token in tokens if len(token) >= 3 and not token.isdigit() and token not in SAME_EVENT_STOP_WORDS}


def same_event(left_title: str, right_title: str) -> bool:
    """Two headlines from different outlets about one event (used for the last 24 hours only)."""
    left, right = _event_stems(left_title), _event_stems(right_title)
    if not left or not right:
        return False
    shared = len(left & right)
    return shared >= 3 and shared / min(len(left), len(right)) >= 0.4


# User (2026-12-14): the same crime was posted again from another outlet in other words
# ("borcunu isteyen kisi silahla vuruldu" / "Borcunu istedi, silahla vuruldu!").
# For crime and attack headlines only: four-letter stems, generic topic words ignored,
# and a shared place or person name counts as strong evidence.
_CRIME_EVENT_RE = re.compile(r"cinayet|vurul|öldür|bıçak|silah|saldırı|kurşun|patla|kalaşnikof|yaral|gözaltı|tutukla|şehit", re.IGNORECASE)
_CRIME_GENERIC = {"isra", "gazz", "fili", "oper", "penç", "kili", "sald", "şehi", "yara", "öldü", "son", "daki",
                  "habe", "flaş", "acil", "ista", "anka", "izmi", "türk", "polis"}


def _crime_tokens(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).replace("İ", "I").replace("i̇", "i")
    return re.findall(r"[^\W_]+", text, re.UNICODE)


def same_crime_event(left_title: str, right_title: str) -> bool:
    if not (_CRIME_EVENT_RE.search(left_title) and _CRIME_EVENT_RE.search(right_title)):
        return False
    def stems(text):
        return {t.casefold()[:4] for t in _crime_tokens(text) if len(t) >= 3 and not t.isdigit()
                and t.casefold() not in SAME_EVENT_STOP_WORDS} - _CRIME_GENERIC
    def names(text):
        return {t.casefold()[:4] for t in _crime_tokens(text) if len(t) >= 4 and t[0].isupper()} - _CRIME_GENERIC
    left, right = stems(left_title), stems(right_title)
    if not left or not right:
        return False
    shared = left & right
    return (len(shared) >= 3 and len(shared) / min(len(left), len(right)) >= 0.25) or \
        (len(shared) >= 2 and bool(shared & names(left_title) & names(right_title)))


# Posted-story state, one record per URL: {"timestamp": ISO time, "fingerprint": ..., "title": ...}.
# It remembers what was posted for 30 days even when a Status is deleted on the phone.
# Older files stored a bare timestamp string per URL; those are read as records too.
STATE_DAYS = 3650  # 2026-12-20 kullanici: "ayni haberi hicbir zaman paylasma" (eskiden 30 gun)


def _read_state(path: str) -> dict[str, dict]:
    try:
        with open(path, encoding="utf-8") as file:
            raw = json.load(file)
    except (OSError, ValueError, TypeError):
        return {}
    if not isinstance(raw, dict):
        return {}
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=STATE_DAYS)
    records: dict[str, dict] = {}
    for url, value in raw.items():
        record = {"timestamp": value} if isinstance(value, str) else value if isinstance(value, dict) else None
        try:
            stamp = dt.datetime.fromisoformat(record["timestamp"])
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=dt.timezone.utc)
        except (TypeError, ValueError, KeyError):
            continue
        if stamp >= cutoff:
            key = canonical_url(url)
            merged = {**records.get(key, {}), **{k: v for k, v in record.items() if v}}
            records[key] = merged
    return records


def _write_state(path: str, records: dict[str, dict]) -> None:
    if not path:
        return
    # A full or read-only disk must not crash a run after the Status was already posted
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        temporary = path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as file:
            json.dump(records, file, ensure_ascii=False)
        os.replace(temporary, path)
    except OSError as exc:
        log(f"could not save posted-story state ({type(exc).__name__}); WhatsApp history still prevents repeats")


def load_posted_urls(path: str) -> set[str]:
    return set(_read_state(path))


def load_story_fingerprints(path: str) -> set[str]:
    return {record["fingerprint"] for record in _read_state(path).values() if record.get("fingerprint")}


def load_recent_titles(path: str, hours: int = 24) -> list[str]:
    """Titles this bot posted in the last `hours`, including Statuses deleted since."""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)
    titles = []
    for record in _read_state(path).values():
        try:
            stamp = dt.datetime.fromisoformat(record.get("posted_at") or "")
        except ValueError:
            continue
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=dt.timezone.utc)
        if record.get("title") and stamp >= cutoff:
            titles.append(record["title"])
    return titles


def save_story_record(path: str, story: Story, instant: bool = False) -> None:
    if not path:
        return
    records = _read_state(path)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    records[canonical_url(story.link)] = {"timestamp": now, "posted_at": now, "fingerprint": story_fingerprint(story), "title": story.title,
                                          # Posted outside the 4h15m schedule (instant); such posts do not reset it
                                          "breaking": bool(instant),
                                          "funny": instant == "funny",
                                          "martyr": is_martyr_news(story),
                                          "school": is_school_attack_now(story),
                                          "blast": is_explosion_now(story),
                                          "disaster": is_disaster_now(story),
                                          # Which of the user's three timers this post counts for
                                          "kind": story_kind(story)}
    _write_state(path, records)


def last_post_of_kind(path: str, kind: str) -> float | None:
    """Newest post of this kind from this bot's records. Records made before kinds existed
    count as 'other' (they were regular posts)."""
    stamps = []
    for record in _read_state(path).values():
        # Instant posts do not reset the timers (guard rule 2)
        if (record.get("kind") or "other") != kind or record.get("breaking"):
            continue
        try:
            stamps.append(dt.datetime.fromisoformat(record["posted_at"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return max(stamps) if stamps else None


def last_instant_post(path: str) -> float | None:
    """Newest instant post (funny/viral/reaction or very important breaking) from this bot's records,
    or a martyr/school/explosion/disaster post any bot put on the shared Status."""
    stamps = [float(x) for x in STATUS_SEEN.values()]
    for record in _read_state(path).values():
        if not record.get("breaking"):
            continue
        try:
            stamps.append(dt.datetime.fromisoformat(record["posted_at"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return max(stamps) if stamps else None


def last_martyr_post(path: str, field: str = "martyr") -> float | None:
    """Newest martyr (or school attack) news post from this bot's records or the shared Status history."""
    stamps = [STATUS_SEEN[field]] if field in STATUS_SEEN else []
    for record in _read_state(path).values():
        if not record.get(field):
            continue
        try:
            stamps.append(dt.datetime.fromisoformat(record["posted_at"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return max(stamps) if stamps else None


def last_funny_post(path: str) -> float | None:
    """Newest funny/laughing-emoji instant post from this bot's records."""
    stamps = []
    for record in _read_state(path).values():
        if not record.get("funny"):
            continue
        try:
            stamps.append(dt.datetime.fromisoformat(record["posted_at"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return max(stamps) if stamps else None


def last_post_from_state(path: str) -> float | None:
    """Newest Status this bot posted, from its own records."""
    stamps = []
    for record in _read_state(path).values():
        try:
            stamps.append(dt.datetime.fromisoformat(record["posted_at"]).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return max(stamps) if stamps else None


def last_normal_post_time(path: str, last_posted: float | None) -> float | None:
    """User's rule: the 2h15m schedule counts from the last NORMAL post. If the newest Status on the
    account is one of this bot's emergency posts, use this bot's last regular post instead."""
    if last_posted is None:
        return None
    breaking_times, normal_times = [], []
    for record in _read_state(path).values():
        try:
            stamp = dt.datetime.fromisoformat(record["posted_at"]).timestamp()
        except (KeyError, TypeError, ValueError):
            continue
        (breaking_times if record.get("breaking") else normal_times).append(stamp)
    if breaking_times and abs(max(breaking_times) - last_posted) <= 180 and (not normal_times or max(breaking_times) > max(normal_times)):
        return max(normal_times) if normal_times else None
    return last_posted


def save_posted_url(path: str, url: str) -> None:
    if not path:
        return
    records = _read_state(path)
    key = canonical_url(url)
    records[key] = {**records.get(key, {}), "timestamp": dt.datetime.now(dt.timezone.utc).isoformat()}
    _write_state(path, records)


def sync_posted_urls(path: str, observed_urls: set[str]) -> None:
    """Merge current WhatsApp Status URLs into persistent state; preserve recent offline records."""
    if not path:
        return
    records = _read_state(path)
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    for url in observed_urls:
        key = canonical_url(url)
        records[key] = {**records.get(key, {}), "timestamp": now}
    _write_state(path, records)


def previously_posted(session: str, h: dict[str, str]) -> tuple[set[str], set[str], float | None, list[str]]:
    seen: set[str] = set()
    last_posted: float | None = None
    headlines: set[str] = set()
    recent_titles: list[str] = []
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=30)
    recent_cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)
    page_size = 100
    max_pages = 100
    for page_number in range(max_pages):
        offset = page_number * page_size
        response = requests.get(
            f"{WAHA_URL}/api/{session}/chats/status%40broadcast/messages",
            headers=h,
            params={"limit": page_size, "offset": offset, "downloadMedia": "false"},
            timeout=35,
        )
        response.raise_for_status()
        data = response.json()
        messages = data if isinstance(data, list) else data.get("messages", [])
        if not messages:
            break
        oldest_timestamp = None
        for item in messages:
            if not item.get("fromMe"):
                continue
            stamp = item.get("timestamp")
            if stamp:
                try:
                    last_posted = max(last_posted or 0.0, float(stamp))
                    timestamp = dt.datetime.fromtimestamp(float(stamp), tz=dt.timezone.utc)
                    oldest_timestamp = timestamp if oldest_timestamp is None else min(oldest_timestamp, timestamp)
                    if timestamp < cutoff:
                        continue
                except (TypeError, ValueError, OSError, OverflowError):
                    pass
            body = item.get("body", "") or ""
            for link in re.findall(r"https?://[^\s<>]+", body):
                seen.add(canonical_url(link.rstrip(".,)")))
            # Own Status headlines on every page, including those posted by the other
            # bot (GitHub/TSArena or PC Docker) on the same WhatsApp account, so the same
            # news from another site is not posted again.
            headline = re.split(r"\r?\n|\\n", body.removeprefix("🔴").strip(), maxsplit=1)[0].strip()
            if len(re.sub(r"\W", "", headline)) >= 20:
                fingerprint = story_fingerprint(Story(headline, "https://status.local/item", "status-history", None, "", None, 0))
                if fingerprint:
                    headlines.add(fingerprint)
                try:
                    if stamp and dt.datetime.fromtimestamp(float(stamp), tz=dt.timezone.utc) >= recent_cutoff:
                        recent_titles.append(headline)
                        note_status_seen(headline, float(stamp))
                except (TypeError, ValueError, OSError, OverflowError):
                    pass
        # WAHA may return only a bounded recent window even when a larger offset is requested.
        if oldest_timestamp is not None and oldest_timestamp < cutoff:
            break
    return seen, headlines, last_posted, recent_titles


# Several bots post to this WhatsApp account (PC Docker, GitHub via TSArena, Fly). They see each
# other's Statuses in the account's Status history; these two checks close the remaining gaps.
MIN_GAP_ANY_BOT_MINUTES = float(os.getenv("MIN_GAP_ANY_BOT_MINUTES", "3"))
_jitter_done = False


# Order of the bots: the first active one posts, the others stand by. Each bot reports to the
# coordinator on the TSArena server every poll (deploy/status_revoke_sync.py, /bot/beat) and
# claims a story there before posting it (/bot/claim).
BOT_ROLE = os.getenv("BOT_ROLE", "").strip().lower()
COORDINATOR_URL = os.getenv("COORDINATOR_URL", "").rstrip("/")
# User's order: PC Docker first, then TSArena (the GitHub bot posting through TSArena's WAHA),
# then Fly, then Render (a GitHub job posting through Render's WAHA)
BOT_ORDER = ("pc", "oracle", "fly", "render")
# Every bot scans every 15 minutes at the same clock minutes; one missed scan is tolerated
BEAT_TIMEOUT_MINUTES = {"pc": 25, "oracle": 25, "fly": 25, "render": 25}
# Same scan times for every bot (GitHub is dispatched by TSArena at :00/:15/:30/:45)
POLL_AT_MINUTES = [int(m) for m in os.getenv("NEWS_POLL_AT_MINUTES", "0,15,30,45").split(",") if m.strip().isdigit()]
FLY_PING_URL = os.getenv("FLY_PING_URL", "https://waha-bvu8zw.fly.dev/ping")
# Without the coordinator, a standby bot posts only when nobody has posted for this long
FALLBACK_QUIET_MINUTES = 60
# When the TSArena server is down altogether, the GitHub bot cannot post either (it posts
# through TSArena's WAHA), so Fly takes over once nobody has posted for this long
# (and nobody posted for longer than the regular interval, so the PC is off too)
TSARENA_DOWN_QUIET_MINUTES = float(os.getenv("TSARENA_DOWN_QUIET_MINUTES", "150"))


def fly_server_down() -> bool:
    try:
        return requests.get(FLY_PING_URL, timeout=20).status_code >= 500
    except Exception:
        return True


def oracle_server_down() -> bool:
    """True when the TSArena server does not answer at all (not merely an older coordinator)."""
    try:
        response = requests.get(f"{COORDINATOR_URL}/", timeout=15)
        return response.status_code >= 500
    except Exception:
        return True


def _coordinator(path: str, body: dict | None = None) -> tuple[int, dict] | None:
    if not (COORDINATOR_URL and BOT_ROLE in BOT_ORDER):
        return None
    headers = {"X-Api-Key": os.getenv("WAHA_API_KEY", ""), "Content-Type": "application/json"}
    try:
        if body is None:
            response = requests.get(f"{COORDINATOR_URL}{path}", headers=headers, timeout=15)
        else:
            response = requests.post(f"{COORDINATOR_URL}{path}", headers=headers, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), timeout=15)
        data = response.json()
    except Exception:
        return None
    if response.status_code not in (200, 409) or not isinstance(data, dict):
        return None
    return response.status_code, data


def my_turn(last_posted: float | None) -> bool:
    """Report this bot as active, and post only when no bot before it in BOT_ORDER is active."""
    if not BOT_ROLE or not COORDINATOR_URL or BOT_ROLE not in BOT_ORDER:
        return True
    reply = _coordinator("/bot/beat", {"bot": BOT_ROLE})
    if reply is None:
        if BOT_ROLE == BOT_ORDER[0]:
            return True
        minutes_quiet = float("inf") if last_posted is None else (time.time() - last_posted) / 60
        if oracle_server_down():
            # TSArena is down: its bot cannot post, so Fly takes over (once the PC has gone quiet too),
            # and Render only when Fly is down as well
            if BOT_ROLE == "fly" and minutes_quiet >= TSARENA_DOWN_QUIET_MINUTES:
                log(f"TSArena server unreachable and no Status for {minutes_quiet:.0f} min; the fly bot takes over")
                return True
            if BOT_ROLE == "render" and minutes_quiet >= TSARENA_DOWN_QUIET_MINUTES and fly_server_down():
                log(f"TSArena and Fly unreachable and no Status for {minutes_quiet:.0f} min; the render bot takes over")
                return True
            log(f"TSArena server unreachable; the {BOT_ROLE} bot stands by")
            return False
        # TSArena answers but has no coordinator yet: post only after a long quiet spell
        if minutes_quiet < FALLBACK_QUIET_MINUTES:
            log(f"coordinator not available on TSArena yet; the {BOT_ROLE} bot stands by while Statuses are being posted")
            return False
        return True
    beats = reply[1].get("beats") or {}
    now = float(reply[1].get("now") or time.time())
    for role in BOT_ORDER[:BOT_ORDER.index(BOT_ROLE)]:
        try:
            age = (now - float(beats[role])) / 60
        except (KeyError, TypeError, ValueError):
            continue
        if age < BEAT_TIMEOUT_MINUTES[role]:
            log(f"the {role} bot is active (reported {age:.1f} min ago); the {BOT_ROLE} bot stands by")
            return False
    return True


def claim_story(story: Story) -> bool:
    """Claim a story before posting it; False when another bot already has it (or the same event)."""
    reply = _coordinator("/bot/claim", {"bot": BOT_ROLE, "url": canonical_url(story.link), "title": story.title})
    if reply is None:
        return True
    if reply[0] == 409:
        log(f"story already claimed by the {reply[1].get('by')} bot; skipping: source={story.source}")
        return False
    return True


def another_bot_just_posted(last_posted: float | None) -> bool:
    """True when any bot posted in the last few minutes, so the bots never post in a burst."""
    if last_posted is None or os.getenv("IGNORE_POST_INTERVAL", "false").lower() == "true":
        return False
    elapsed = (time.time() - last_posted) / 60
    if elapsed < MIN_GAP_ANY_BOT_MINUTES:
        log(f"a Status was posted {elapsed:.1f} min ago (any bot); waiting {MIN_GAP_ANY_BOT_MINUTES:.0f} min between posts")
        return True
    return False


def still_unposted(story: Story, session: str, h: dict[str, str]) -> bool:
    """Right before posting: wait a random moment, then read the Status history again, so two bots
    that picked the same news at the same time do not both post it."""
    global _jitter_done
    if not _jitter_done:
        time.sleep(random.uniform(0, float(os.getenv("POST_JITTER_SECONDS", "20"))))
        _jitter_done = True
    try:
        seen, headlines, last_posted, recent_titles = previously_posted(session, h)
    except Exception as exc:
        log(f"could not re-read the Status history before posting; skipping to avoid a duplicate ({type(exc).__name__})")
        return False
    if canonical_url(story.link) in seen or any(same_event(story.title, title) or same_crime_event(story.title, title) for title in recent_titles):
        log(f"another bot has just posted this news; skipping: source={story.source}")
        return False
    if any(headline_similarity(story_fingerprint(story), old) >= 0.65 for old in headlines):
        log(f"another bot has just posted the same news; skipping: source={story.source}")
        return False
    return not another_bot_just_posted(last_posted)


def too_soon(last_posted: float | None, env_name: str) -> bool:
    interval = float(os.getenv(env_name, "0"))
    if interval <= 0 or last_posted is None or os.getenv("IGNORE_POST_INTERVAL", "false").lower() == "true":
        return False
    # Runs start every 15 minutes and are often a few minutes late, so allow some slack
    slack = float(os.getenv("POST_INTERVAL_SLACK_MINUTES", "0"))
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
    candidate_numbers: set[str] = set()
    for contact in contacts:
        jid = contact.get("id", "")
        phone_jid = jid if jid.endswith("@c.us") else lids.get(jid, "")
        number = re.sub(r"\D", "", phone_jid.split("@", 1)[0])
        if number and number not in blocked:
            candidate_numbers.add(number)

    def verify_number(number: str) -> tuple[str, str | None]:
        try:
            response = requests.get(
                f"{WAHA_URL}/api/contacts/check-exists",
                params={"session": session, "phone": number},
                headers=h,
                timeout=35,
            )
            response.raise_for_status()
            result = response.json()
        except (requests.RequestException, ValueError):
            return number, None  # not verified: left out rather than guessed
        if not result.get("numberExists"):
            return number, None
        # GOWS status broadcasts are built against phone-number JIDs; check-exists may
        # return a LID as chatId, so prefer its canonical PN result.
        chat_id = result.get("pn") or result.get("chatId")
        return number, chat_id if chat_id and re.search(r"@(c\.us|lid)$", chat_id) else None

    recipient_by_number: dict[str, str] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        for number, chat_id in executor.map(verify_number, sorted(candidate_numbers)):
            if chat_id:
                recipient_by_number[number] = chat_id

    me = requests.get(f"{WAHA_URL}/api/sessions/{session}/me", headers=h, timeout=20)
    me.raise_for_status()
    own = (me.json() or {}).get("id", "")
    own_phone = own if own.endswith("@c.us") else lids.get(own, "")
    own_number = re.sub(r"\D", "", own_phone.split("@", 1)[0]) if own_phone else ""
    if own_number and own_number not in blocked and own.endswith("@lid"):
        verified_own = next((jid for number, jid in recipient_by_number.items() if number == own_number), None)
        if verified_own:
            recipient_by_number[own_number] = verified_own
    recipients = list(dict.fromkeys(recipient_by_number.values()))
    log(f"Status audience: {len(recipients)} verified unique chats from {len(candidate_numbers)} phone numbers; excluded {len(blocked)} blocked numbers")
    return recipients


CARD_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
)
CARD_TOPICS = (
    ("DEPREM", ("deprem", "sarsıntı", "büyüklüğünde")),
    ("YANGIN", ("yangın", "alev")),
    ("KAZA", ("kaza", "devrildi", "çarpıştı", "kazası")),
    ("GÜVENLİK", ("cinayet", "öldürüldü", "silahlı", "saldırı", "gözaltı", "tutuklandı", "operasyon", "rehine", "terör", "şehit", "patlama")),
    ("HAVA DURUMU", ("fırtına", "sel", "kar yağışı", "meteoroloji", "sağanak", "hortum")),
    ("EKONOMİ", ("dolar", "euro", "faiz", "enflasyon", "borsa", "altın", "zam", "asgari ücret", "merkez bankası")),
    ("SPOR", ("maç", "gol", "galatasaray", "fenerbahçe", "beşiktaş", "trabzonspor", "teknik direktör", "milli takım")),
    ("SİYASET", ("cumhurbaşkanı", "bakan", "meclis", "seçim", "chp", "ak parti", "mhp", "milletvekili")),
    ("DÜNYA", ("abd", "rusya", "ukrayna", "israil", "gazze", "iran", "avrupa", "trump", "putin")),
    ("SAĞLIK", ("hastane", "salgın", "virüs", "aşı", "sağlık")),
    ("EĞİTİM", ("okul", "öğrenci", "meb", "üniversite", "sınav")),
)


def card_topic(story: "Story") -> str:
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}").casefold()
    for label, words in CARD_TOPICS:
        if any(_contains_news_term(text, word) for word in words):
            return label
    return "GÜNDEM"


def _card_font(size: int):
    from PIL import ImageFont
    for path in CARD_FONT_PATHS:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size=size)


def _wrap(draw, text: str, font, width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def event_photo(story: "Story") -> tuple[bytes, str] | None:
    """User (2026-12-23): "kart haberle alakali olsun". The real photo of the same event from another outlet
    (news search, last 36 hours, clearly the same headline): (image bytes, outlet)."""
    from urllib.parse import parse_qs, quote
    query = re.sub(r"\s+", " ", re.sub(r"[^\w\s'’]", " ", re.sub(r"(?i)son\s+dak[iıİ]ka", " ", story.title))).strip()[:110]
    if len(query) < 15:
        return None
    try:
        reply = requests.get(f"https://www.bing.com/news/search?format=rss&setlang=tr&cc=TR&q={quote(query)}", headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
        entries = feedparser.parse(reply.content).entries
    except Exception as exc:
        log(f"news photo search failed ({type(exc).__name__})")
        return None
    found = []
    for entry in entries[:15]:
        stamp = entry.get("published_parsed")
        if not stamp or time.time() - calendar.timegm(stamp) > 36 * 3600:
            continue
        title = html.unescape(entry.get("title", ""))
        close = headline_similarity(story.title, title)
        if close >= 0.6 and same_event(story.title, title):
            link = entry.get("link", "")
            found.append((close, parse_qs(urlparse(link).query).get("url", [link])[0]))
    for _close, link in sorted(found, reverse=True)[:5]:
        try:
            url = page_image(link)
            if not url or re.search(r"temsili|arsiv|arşiv|son-?dakika\.", url, re.I):
                continue
            data, _kind = download_image_bytes(url)
            from io import BytesIO
            from PIL import Image
            if min(Image.open(BytesIO(data)).size) >= 350:
                return data, urlparse(link).netloc.removeprefix("www.")
        except Exception:
            continue
    return None


def shows_event(story: "Story", photo: bytes) -> bool:
    """User (2026-12-23): "goruntu temsili ise belirtsin, degilse belirtmesin". Outlets often use archive pictures too, so
    models that can see look at it; anything not clearly the event itself is labelled."""
    base = os.getenv("NEWS_CHECKER_URL") or re.sub(r":\d+/?$", ":8792", os.getenv("IG_READER_URL", ""))
    if not base:
        return False
    try:
        from io import BytesIO
        from PIL import Image
        small = Image.open(BytesIO(photo)).convert("RGB")
        small.thumbnail((640, 640))
        output = BytesIO()
        small.save(output, format="JPEG", quality=65)
        reply = requests.post(f"{base}/denetle", json={"tur": "resim", "baslik": card_title(story), "ozet": story.summary[:500],
                                                       "resim": base64.b64encode(output.getvalue()).decode("ascii")}, timeout=130)
        reply.raise_for_status()
        return reply.json().get("karar") == "evet"
    except Exception as exc:
        log(f"photo check failed ({type(exc).__name__}); labelled as symbolic")
        return False


def make_photo_card(story: "Story", breaking: bool, photo: bytes, credit: str, symbolic: bool) -> bytes | None:
    """News card with a picture on top. `symbolic`: the picture is not from this event, and the card says so."""
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw, ImageOps
        picture = ImageOps.fit(Image.open(BytesIO(photo)).convert("RGB"), (1080, 700), Image.LANCZOS)
    except Exception as exc:
        log(f"photo card failed ({type(exc).__name__}); using the plain card")
        return None
    width, height, margin = 1080, 1350, 64
    base, accent = (10, 20, 40), (211, 38, 38) if breaking else (38, 92, 170)  # user liked the blue card: always blue, only the badge turns red
    image = Image.new("RGB", (width, height), base)
    image.paste(picture, (0, 0))
    fade = Image.linear_gradient("L").resize((width, 260))
    image.paste(Image.new("RGB", (width, 260), base), (0, 440), fade)
    draw = ImageDraw.Draw(image)
    badge_font = _card_font(40)
    badge = "SON DAKİKA" if breaking else card_topic(story)
    draw.rounded_rectangle([margin, 640, margin + int(draw.textlength(badge, font=badge_font)) + 48, 710], radius=14, fill=accent)
    draw.text((margin + 24, 675), badge, font=badge_font, fill=(255, 255, 255), anchor="lm")
    if symbolic:
        note_font = _card_font(32)
        note = "Temsili görsel"
        note_width = int(draw.textlength(note, font=note_font)) + 36
        draw.rounded_rectangle([width - 28 - note_width, 28, width - 28, 82], radius=12, fill=(0, 0, 0))
        draw.text((width - 28 - note_width // 2, 55), note, font=note_font, fill=(255, 255, 255), anchor="mm")
    title = card_title(story)
    for size in (66, 60, 54, 48, 42, 36):
        title_font = _card_font(size)
        lines = _wrap(draw, title, title_font, width - 2 * margin)
        if len(lines) * size * 1.24 <= 440:
            break
    y = 750
    for line in lines[:10]:
        draw.text((margin, y), line, font=title_font, fill=(255, 255, 255))
        y += int(size * 1.24)
    small = _card_font(30)
    source = story.page_name if story.source.startswith(SOCIAL_PREFIXES) and story.page_name else story.source
    stamp = (story.published or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone(dt.timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")
    draw.line([(margin, height - 130), (width - margin, height - 130)], fill=(255, 255, 255), width=2)
    draw.text((margin, height - 95), f"Kaynak: {source}"[:40], font=small, fill=(235, 235, 235), anchor="lm")
    draw.text((width - margin, height - 95), stamp, font=small, fill=(235, 235, 235), anchor="rm")
    if credit:
        draw.text((margin, height - 50), f"Görsel: {credit}"[:62], font=_card_font(26), fill=(190, 190, 190), anchor="lm")
    output = BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()


def card_title(story: "Story") -> str:
    """Headline for a card: no "Son dakika" prefix and no emoji (the card font draws those as empty boxes)."""
    title = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D\u20E3]", " ", story.title)
    title = re.sub(r"(?i)^\s*son\s+dak[iıİI]ka\b(?:\s+haber(?:[iıİI]|ler[iıİI])\b)?\s*[:!\-–|]*\s*", "", title)
    return re.sub(r"\s+", " ", title).strip()


def make_news_card(story: "Story", breaking: bool) -> bytes | None:
    """A plain news card for a story without its own image: topic, headline, source.

    Drawn locally, never generated by AI, so nothing unwanted can appear on it.
    Returns None when Pillow is not installed.
    """
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    width, height, margin = 1080, 1350, 80
    top, bottom = ((183, 28, 28), (74, 8, 8)) if breaking else ((21, 42, 74), (8, 16, 33))
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    for y in range(height):
        mix = y / (height - 1)
        draw.line([(0, y), (width, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * mix) for i in range(3)))
    badge_font = _card_font(46)
    badge = "SON DAKİKA" if breaking else "HABER"
    badge_width = int(draw.textlength(badge, font=badge_font)) + 60
    draw.rounded_rectangle([margin, 110, margin + badge_width, 190], radius=18, fill=(255, 255, 255))
    draw.text((margin + 30, 150), badge, font=badge_font, fill=top, anchor="lm")
    topic_font = _card_font(40)
    draw.text((margin, 260), card_topic(story), font=topic_font, fill=(255, 214, 102), anchor="lm")
    draw.line([(margin, 300), (width - margin, 300)], fill=(255, 255, 255), width=3)
    title = card_title(story)
    for size in (76, 68, 60, 54, 48, 42):
        title_font = _card_font(size)
        lines = _wrap(draw, title, title_font, width - 2 * margin)
        if len(lines) * size * 1.25 <= 800:
            break
    lines = lines[:13]
    y = 350
    for line in lines:
        draw.text((margin, y), line, font=title_font, fill=(255, 255, 255))
        y += int(size * 1.25)
    footer_font = _card_font(36)
    source = story.page_name if story.source.startswith(SOCIAL_PREFIXES) and story.page_name else story.source
    stamp = (story.published or dt.datetime.now(dt.timezone.utc)).astimezone(dt.timezone(dt.timedelta(hours=3))).strftime("%d.%m.%Y %H:%M")
    draw.line([(margin, height - 170), (width - margin, height - 170)], fill=(255, 255, 255), width=2)
    draw.text((margin, height - 110), f"Kaynak: {source}"[:60], font=footer_font, fill=(235, 235, 235), anchor="lm")
    draw.text((width - margin, height - 110), stamp, font=footer_font, fill=(235, 235, 235), anchor="rm")
    output = BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()


VIDEO_CAPTION_LIMIT = int(os.getenv("VIDEO_CAPTION_LIMIT", "950"))


def video_part_captions(story: Story, details: str, cities: list[str], total: int) -> list[str]:
    """One caption per video part: everything under part 1 when it fits; only the overflow goes
    under part 2 (and on), and parts with nothing left get no caption."""
    if story.source.startswith(SOCIAL_PREFIXES):
        handle = story.source.split("/", 1)[1]
        footer = f"@{handle} | {story.page_name or handle}\n{story.link}"
    else:
        footer = f"{story.source}\n{story.link}"
    if cities:
        footer = f"\U0001F4CD {', '.join(cities)}\n{footer}"
    text = story.title.strip()
    if details:
        text = f"{text}\n{details}"
    # User's rule (2026-12-14): the whole caption goes under part 1 when it fits there and the
    # other parts get no text; only what does not fit under part 1 moves on to part 2, and so on.
    full = f"{text}\n\n{footer}"
    captions: list[str] = []
    rest = full
    while rest and len(captions) < total:
        if len(rest) <= VIDEO_CAPTION_LIMIT or len(captions) == total - 1:
            if len(rest) > VIDEO_CAPTION_LIMIT:  # last part and still too long: keep the source line
                # User (2026-12-17): never stop mid-word ("Veysi Ç…"); end at the last whole
                # sentence or "—" item that fits, then the source line.
                keep = max(0, VIDEO_CAPTION_LIMIT - len(footer) - 2)
                body = rest[: len(rest) - len(footer)].rstrip()
                window = body[:keep]
                ends = [m.end() for m in re.finditer(r"[.!?](?=\s)|\n| (?=[—•] )", window)]
                cut = max(ends, default=0)
                if cut < keep // 3:
                    cut = window.rfind(" ")
                    if cut <= 0:
                        cut = keep
                rest = window[:cut].rstrip(" —•") + "\n\n" + footer
            captions.append(rest)
            rest = ""
            break
        window = rest[:VIDEO_CAPTION_LIMIT]
        cut = max((m.end() for m in re.finditer(r"[.!?…](?=\s)|\n", window)), default=0)
        if cut < VIDEO_CAPTION_LIMIT // 2:  # no sentence end late enough: cut at a word
            cut = window.rfind(" ")
            if cut < VIDEO_CAPTION_LIMIT // 2:
                cut = VIDEO_CAPTION_LIMIT
        captions.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return captions + [""] * (total - len(captions))


def post_story(story: Story, session: str, h: dict[str, str], recipients: list[str] | None, allow_text: bool = False, allow_card: bool = False) -> bool:
    if story.source.startswith(SOCIAL_PREFIXES):
        handle = story.source.split('/', 1)[1]
        page_name = story.page_name or handle
        attribution = f"@{handle} | {page_name}\n{story.link}"
    else:
        attribution = f"{story.source}\n{story.link}"
    details = story_details(story)
    if details:
        attribution = f"{details}\n\n{attribution}"
    elif not story.source.startswith(SOCIAL_PREFIXES):
        # User's rule: no headline-only news; the next story gets its turn
        log(f"no article text found for the caption; skipping headline-only story; source={story.source}")
        return False
    try:
        cities = story_cities(story, details)
    except Exception as exc:  # the city line is optional; never lose a post over it
        log(f"city lookup failed ({type(exc).__name__}); posting without it")
        cities = []
    if cities:
        # User's rule: name the city when the news has one
        attribution = f"\U0001F4CD {', '.join(cities)}\n{attribution}"
    else:
        try:
            country = story_country(story, details)
        except Exception as exc:  # optional line; never lose a post over it
            log(f"country lookup failed ({type(exc).__name__})")
            country = ""
        if country:
            # User's rule (2026-12-19): news from abroad names the country
            attribution = f"\U0001F4CD {country}\n{attribution}"
    caption = attribution
    if story.video_url:
        try:
            video_parts = prepare_status_video_parts(story.video_url)
        except Exception as exc:
            log(f"video preparation failed; skipping instead of posting an unrelated text status ({type(exc).__name__}: {exc})")
            return False
        total = len(video_parts)
        part_captions = video_part_captions(story, details, cities, total)
        for index, part in enumerate(video_parts, start=1):
            # User's rule (2026-12-14): text under part 1; only what does not fit there goes under the next part
            part_caption = part_captions[index - 1]
            body = {"file": {"mimetype": "video/mp4", "data": part.split(",", 1)[1], "filename": f"status-{index}.mp4"}, "convert": False}
            if part_caption:  # empty: the text already fit under an earlier part
                body["caption"] = part_caption
            if recipients is not None:
                body["contacts"] = recipients
            try:
                result = requests.post(f"{WAHA_URL}/api/{session}/status/video", headers=h, json=body, timeout=180)
            except requests.RequestException as exc:
                log(f"video status part {index}/{total} request failed ({type(exc).__name__}); not retrying as a text-only post")
                return index > 1  # earlier parts are already on the Status: record it so it is not reposted
            if not result.ok:
                log(f"video status part {index}/{total} failed HTTP {result.status_code}; not posting a text-only version")
                return index > 1
            log(f"posted video status part {index}/{total}; score={story.score}; source={story.source}")
        return True
    if story.image_url:
        try:
            image_data, content_type = download_image_bytes(story.image_url)
            body = {"file": {"mimetype": content_type, "data": base64.b64encode(image_data).decode("ascii"), "filename": "news-image"}, "caption": f"{story.title}\n{attribution}"}
            if recipients is not None:
                body["contacts"] = recipients
            result = requests.post(f"{WAHA_URL}/api/{session}/status/image", headers=h, json=body, timeout=90)
            result.raise_for_status()
            del image_data, body
            log(f"posted image status; score={story.score}; source={story.source}; temp_files_created=false")
            return True
        except Exception as exc:
            log(f"image status failed; skipping story rather than posting text-only news ({type(exc).__name__})")
            return False
    if allow_card:
        card = None
        real = event_photo(story)
        if real:
            card = make_photo_card(story, is_breaking(story), real[0], real[1], symbolic=not shows_event(story, real[0]))
            if card:
                log(f"news card with the event's own photo from {real[1]}")
        card = card or make_news_card(story, is_breaking(story))
        if card:
            body = {"file": {"mimetype": "image/jpeg", "data": base64.b64encode(card).decode("ascii"), "filename": "news-card.jpg"}, "caption": f"{story.title}\n{attribution}"}
            if recipients is not None:
                body["contacts"] = recipients
            try:
                result = requests.post(f"{WAHA_URL}/api/{session}/status/image", headers=h, json=body, timeout=90)
                result.raise_for_status()
                log(f"posted news card status; score={story.score}; source={story.source}")
                return True
            except Exception as exc:
                log(f"news card status failed ({type(exc).__name__}); source={story.source}")
    if allow_text:
        # Important breaking news goes out as a text Status even without media
        body = {"text": f"🔴 {story.title}\n\n{attribution}", "backgroundColor": os.getenv("BREAKING_TEXT_COLOR", "#b71c1c"), "font": 0, "linkPreview": True}
        if recipients is not None:
            body["contacts"] = recipients
        try:
            result = requests.post(f"{WAHA_URL}/api/{session}/status/text", headers=h, json=body, timeout=90)
            result.raise_for_status()
        except Exception as exc:
            log(f"text status failed ({type(exc).__name__}); source={story.source}")
            return False
        log(f"posted breaking text status without media; score={story.score}; source={story.source}")
        return True
    log(f"skipping story without an image or video; no local media file created; source={story.source}")
    return False


# ---------------------------------------------------------------------------------------------
# Special-day greetings (user, 2026-12-10): on kandil nights, the first day of the bayrams, the
# start of Ramazan, national holidays and well-known days (Öğretmenler Günü, Anneler Günü, Polis
# Haftası ...) post ONE greeting Status from the active bot, from SPECIAL_DAY_HOUR (Turkey time).
# Religious dates come from Diyanet's official lists (vakithesaplama.diyanet.gov.tr, 2027: icerik=154,
# 2028: icerik=185); a kandil is listed on the date whose evening the kandil night begins.
# Extend RELIGIOUS_DAYS each year from the next Diyanet list.
# ---------------------------------------------------------------------------------------------
TR_TZ = dt.timezone(dt.timedelta(hours=3))
SPECIAL_DAY_HOUR = int(os.getenv("SPECIAL_DAY_HOUR", "0"))  # user 2026-12-10: post at once, no waiting
SPECIAL_DAYS_ENABLED = os.getenv("SPECIAL_DAYS_ENABLED", "true").lower() == "true"

RELIGIOUS_DAYS = {
    "2026-12-10": "regaip",
    "2027-01-04": "mirac", "2027-01-22": "berat", "2027-02-08": "ramazan", "2027-03-05": "kadir",
    "2027-03-09": "ramazan_bayrami", "2027-05-16": "kurban_bayrami", "2027-06-06": "hicri_yilbasi",
    "2027-08-13": "mevlid", "2027-11-29": "uc_aylar", "2027-12-02": "regaip", "2027-12-24": "mirac",
    "2028-01-11": "berat", "2028-01-28": "ramazan", "2028-02-22": "kadir", "2028-02-26": "ramazan_bayrami",
    "2028-05-05": "kurban_bayrami", "2028-05-25": "hicri_yilbasi", "2028-08-02": "mevlid",
    "2028-11-18": "uc_aylar", "2028-11-23": "regaip", "2028-12-13": "mirac", "2028-12-30": "berat",
}
FIXED_DAYS = {
    "01-01": "yilbasi", "03-08": "kadinlar", "03-12": "istiklal_marsi", "03-14": "tip", "03-18": "canakkale", "04-10": "polis",
    "04-23": "23_nisan", "05-01": "emek", "05-03": "turkculuk", "05-19": "19_mayis", "06-14": "jandarma", "07-15": "15_temmuz",
    "08-30": "zafer", "09-19": "gaziler", "10-29": "cumhuriyet", "11-10": "10_kasim", "11-24": "ogretmenler",
    # 2026-12-22 kullanici: gecmisteki sehit gunleri de gunu gelince paylasilsin (Sarikamis ornegi)
    "12-22": "sarikamis", "01-05": "fethi_sekin", "02-27": "idlib", "05-24": "bingol",
    "07-20": "kibris", "08-11": "eren_bulbul", "10-03": "aktutun", "10-21": "daglica", "11-11": "c130",
    "12-10": "besiktas", "12-17": "kayseri", "06-09": "aybuke_yalcin", "03-31": "kiraz",
    "01-12": "pence_2024",
    "02-14": "gara",
    "02-17": "merasim",
    "03-04": "bitlis",
    "04-04": "dumlupinar",
    "05-31": "senoba",
    "07-06": "metan",
    "07-14": "silvan",
    "08-26": "cizre",
    "09-05": "afyon",
    "09-06": "daglica_2015",
    "09-08": "igdir",
    "10-19": "cukurca",
}
# 2026-12-29 kullanici: "Sen dini gunler, Turki onemli gunleri bilirsin, sana soylememe gerek yok". Ayni gun FIXED_DAYS'te
# baska bir gun de olabilir, ikisi de paylasilir (user 2026-12-13: every greeting due today goes out)
EXTRA_DAYS = {
    "01-01": "mekke_fethi",
    "01-05": "adana_kurtulus",
    "03-21": "nevruz",
    "05-29": "istanbul_fethi",
    "08-26": "malazgirt",
    "11-15": "kktc",
}
# Kullanici: "sehit olarak polis ve asker olsun", sonra "ogretmen savci da ekleyebilirsin"
MARTYR_DAYS = {"sarikamis", "fethi_sekin", "idlib", "bingol", "kibris", "eren_bulbul", "aktutun",
               "daglica", "c130", "besiktas", "kayseri", "aybuke_yalcin", "kiraz",
               "pence_2024", "gara", "merasim", "bitlis", "dumlupinar", "senoba", "metan", "silvan", "cizre", "afyon", "daglica_2015", "igdir", "cukurca"}
# key: (card title, card subtitle, theme, caption). Themes: din / milli / anma / ozel
SPECIAL_DAY_TEXT = {
    "cuma": ("Hayırlı", "Cumalar", "din",
             "Cumamız mübarek olsun. Bu mübarek günün ülkemize, milletimize ve tüm İslam âlemine hayır, huzur ve bereket "
             "getirmesini dilerim. Dualarınız kabul olsun."),
    "regaip": ("Regaip Kandiliniz", "Mübarek Olsun", "din",
               "Regaip Kandiliniz mübarek olsun. Üç ayların bu ilk kandilinin ülkemize, milletimize ve tüm İslam âlemine "
               "hayır, huzur ve bereket getirmesini dilerim. Dualarınız kabul olsun."),
    "mirac": ("Miraç Kandiliniz", "Mübarek Olsun", "din",
              "Miraç Kandiliniz mübarek olsun. Bu mübarek gecenin gönüllerimize huzur, evlerimize bereket getirmesini dilerim. "
              "Yapılan dualar kabul olsun."),
    "berat": ("Berat Kandiliniz", "Mübarek Olsun", "din",
              "Berat Kandiliniz mübarek olsun. Bu gecenin affa, rahmete ve hayırlara vesile olmasını dilerim. "
              "Dualarınızda bizleri de unutmayın."),
    "kadir": ("Kadir Geceniz", "Mübarek Olsun", "din",
              "Kadir Geceniz mübarek olsun. Bin aydan hayırlı bu gecenin tüm insanlığa huzur ve barış getirmesini dilerim. "
              "Dualarınız kabul olsun."),
    "mevlid": ("Mevlid Kandiliniz", "Mübarek Olsun", "din",
               "Mevlid Kandiliniz mübarek olsun. Peygamber Efendimizin doğum gecesinin ülkemize ve tüm insanlığa hayırlar "
               "getirmesini dilerim. Dualarınız kabul olsun."),
    "mekke_fethi": ("Mekke'nin Fethi", "Kutlu Olsun", "din",
                    "Mekke'nin fethi kutlu olsun. Peygamber Efendimizin affediciliğini, merhametini ve adaletini örnek alan "
                    "bir ömür dilerim."),
    "adana_kurtulus": ("Adana'nın Kurtuluşu", "5 Ocak Kutlu Olsun", "milli",
        "Adana'mızın düşman işgalinden kurtuluşunun yıl dönümü kutlu olsun. Bu şehri canı pahasına savunan kahramanlarımızı rahmet ve minnetle anıyorum."),
    "nevruz": ("Nevruz Bayramı", "Kutlu Olsun", "ozel",
        "Türk dünyasının ortak bayramı Nevruz kutlu olsun. Baharın bereketi, birliği ve kardeşliği hepimizin olsun."),
    "istanbul_fethi": ("İstanbul'un Fethi", "29 Mayıs Kutlu Olsun", "milli",
        "İstanbul'un fethinin yıl dönümü kutlu olsun. Fatih Sultan Mehmet Han'ı ve kahraman ordusunu rahmet ve minnetle anıyorum."),
    "malazgirt": ("Malazgirt Zaferi", "ve Büyük Taarruz", "milli",
        "26 Ağustos: 1071 Malazgirt Zaferi'nin ve 1922 Büyük Taarruz'un yıl dönümü kutlu olsun. Bu vatanı bize yurt yapan bütün kahramanlarımızı rahmetle anıyorum."),
    "kktc": ("Kuzey Kıbrıs", "Türk Cumhuriyeti'nin Kuruluşu Kutlu Olsun", "milli",
        "Kuzey Kıbrıs Türk Cumhuriyeti'nin kuruluş yıl dönümü kutlu olsun. Kıbrıs şehitlerimizi ve gazilerimizi rahmet ve minnetle anıyorum."),
    "uc_aylar": ("Üç Aylarınız", "Hayırlı Olsun", "din",
                 "Üç aylarınız hayırlı olsun. Recep, Şaban ve Ramazan aylarının hepimize sağlık, huzur ve bereket getirmesini "
                 "dilerim. Allah bu ayları idrak etmeyi nasip etsin."),
    "ramazan": ("Hayırlı Ramazanlar", "On bir ayın sultanı geldi", "din",
                "On bir ayın sultanı Ramazan-ı Şerif'e kavuşmanın sevinci içindeyiz. Bu mübarek ayın sağlık, huzur ve "
                "bereketle geçmesini dilerim. Hayırlı Ramazanlar."),
    "ramazan_bayrami": ("Ramazan Bayramınız", "Mübarek Olsun", "din",
                        "Ramazan Bayramınız mübarek olsun. Bayramın sevdiklerinizle birlikte sağlık, mutluluk ve huzur içinde "
                        "geçmesini dilerim. Nice bayramlara."),
    "kurban_bayrami": ("Kurban Bayramınız", "Mübarek Olsun", "din",
                       "Kurban Bayramınız mübarek olsun. Kesilen kurbanların ve edilen duaların kabul olmasını, bayramın "
                       "sevdiklerinizle huzur içinde geçmesini dilerim. Nice bayramlara."),
    "hicri_yilbasi": ("Hicri Yılbaşı", "Hayırlı Olsun", "din",
                      "Hicri yeni yılınız hayırlı olsun. Yeni yılın ülkemize ve tüm İslam âlemine barış, huzur ve bereket "
                      "getirmesini dilerim."),
    "yilbasi": ("Mutlu Yıllar", "Yeni yılınız kutlu olsun", "ozel",
                "Yeni yıl ülkemize, milletimize ve bütün arkadaşlarıma sağlık, huzur, bereket ve bol bol güzel haber getirsin. "
                "Kalbiniz ferah, sofranız bereketli, sevdikleriniz hep yanınızda olsun. Nice mutlu yıllara! 🇹🇷❤️"),
    "kadinlar": ("8 Mart", "Dünya Kadınlar Günü Kutlu Olsun", "ozel",
                 "Dünya Kadınlar Günü kutlu olsun. Hayatımıza değer katan tüm annelerimizin, kızlarımızın ve "
                 "kardeşlerimizin gününü kutlarım."),
    "istiklal_marsi": ("12 Mart", "İstiklal Marşı'nın Kabulü ve Mehmet Akif Ersoy'u Anma Günü", "milli",
                       "12 Mart İstiklal Marşı'nın Kabulü ve Mehmet Akif Ersoy'u Anma Günü'nde milli şairimiz Mehmet Akif "
                       "Ersoy'u rahmet ve minnetle anıyorum."),
    "tip": ("14 Mart", "Tıp Bayramı Kutlu Olsun", "ozel",
            "14 Mart Tıp Bayramı kutlu olsun. Sağlığımız için gece gündüz emek veren tüm doktorlarımıza ve sağlık "
            "çalışanlarımıza teşekkür ederim."),
    "canakkale": ("18 Mart", "Çanakkale Zaferi ve Şehitleri Anma Günü", "anma",
                  "18 Mart Çanakkale Zaferi'nin yıl dönümünde başta Gazi Mustafa Kemal Atatürk olmak üzere tüm "
                  "şehitlerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "polis": ("Polis Haftası", "Kutlu Olsun", "ozel",
              "Türk Polis Teşkilatımızın kuruluş yıl dönümü ve Polis Haftası kutlu olsun. Huzurumuz ve güvenliğimiz için "
              "görev yapan tüm polislerimize teşekkür eder, şehitlerimizi rahmetle anarım."),
    "23_nisan": ("23 Nisan", "Ulusal Egemenlik ve Çocuk Bayramı Kutlu Olsun", "milli",
                 "23 Nisan Ulusal Egemenlik ve Çocuk Bayramı kutlu olsun. Türkiye Büyük Millet Meclisimizin açılışının "
                 "yıl dönümünde tüm çocuklarımızın bayramını kutlarım."),
    "emek": ("1 Mayıs", "Emek ve Dayanışma Günü Kutlu Olsun", "ozel",
             "1 Mayıs Emek ve Dayanışma Günü kutlu olsun. Alın teriyle çalışan tüm emekçilerimizin gününü kutlarım."),
    "turkculuk": ("3 Mayıs", "Türkçülük Günü Kutlu Olsun", "milli",
                  "3 Mayıs Türkçülük Günü kutlu olsun. Milletimizin birliğine ve beraberliğine gönül veren herkesin "
                  "gününü kutlarım."),
    "19_mayis": ("19 Mayıs", "Atatürk'ü Anma, Gençlik ve Spor Bayramı Kutlu Olsun", "milli",
                 "19 Mayıs Atatürk'ü Anma, Gençlik ve Spor Bayramı kutlu olsun. Milli mücadelemizin başladığı bu günde "
                 "tüm gençlerimizin bayramını kutlarım."),
    "jandarma": ("Jandarma Teşkilatı", "Kuruluş Yıl Dönümü Kutlu Olsun", "ozel",
                 "Jandarma Teşkilatımızın kuruluş yıl dönümü kutlu olsun. Huzurumuz için görev yapan tüm jandarma "
                 "personelimize teşekkür eder, şehitlerimizi rahmetle anarım."),
    "15_temmuz": ("15 Temmuz", "Demokrasi ve Milli Birlik Günü", "anma",
                  "15 Temmuz Demokrasi ve Milli Birlik Günü'nde vatanı için canını veren tüm şehitlerimizi rahmetle, "
                  "gazilerimizi minnetle anıyorum."),
    "zafer": ("30 Ağustos", "Zafer Bayramı Kutlu Olsun", "milli",
              "30 Ağustos Zafer Bayramı kutlu olsun. Başta Gazi Mustafa Kemal Atatürk olmak üzere tüm şehit ve "
              "gazilerimizi rahmet ve minnetle anıyorum."),
    "gaziler": ("19 Eylül", "Gaziler Günü Kutlu Olsun", "ozel",
                "19 Eylül Gaziler Günü kutlu olsun. Vatanımız için mücadele eden tüm gazilerimize minnetle, şehitlerimize "
                "rahmetle."),
    "cumhuriyet": ("29 Ekim", "Cumhuriyet Bayramı Kutlu Olsun", "milli",
                   "29 Ekim Cumhuriyet Bayramı kutlu olsun. Cumhuriyetimizin kurucusu Gazi Mustafa Kemal Atatürk'ü ve tüm "
                   "kahramanlarımızı saygı ve minnetle anıyorum."),
    "10_kasim": ("10 Kasım", "Atatürk'ü Saygıyla Anıyoruz", "anma",
                 "Cumhuriyetimizin kurucusu Gazi Mustafa Kemal Atatürk'ü vefatının yıl dönümünde saygı, rahmet ve "
                 "minnetle anıyorum."),
    "ogretmenler": ("24 Kasım", "Öğretmenler Günü Kutlu Olsun", "ozel",
                    "24 Kasım Öğretmenler Günü kutlu olsun. Emeğini ve sevgisini öğrencilerinden esirgemeyen tüm "
                    "öğretmenlerimizin gününü kutlarım."),
    "anneler": ("Anneler Günü", "Kutlu Olsun", "ozel",
                "Anneler Günü kutlu olsun. Başta annem olmak üzere tüm annelerimizin gününü kutlar, aramızdan ayrılan "
                "annelerimizi rahmetle anarım."),
    "babalar": ("Babalar Günü", "Kutlu Olsun", "ozel",
                "Babalar Günü kutlu olsun. Başta babam olmak üzere tüm babalarımızın gününü kutlar, aramızdan ayrılan "
                "babalarımızı rahmetle anarım."),
    "sarikamis": ("22 Aralık 1914 Sarıkamış", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
                  "22 Aralık 1914'te başlayan Sarıkamış Harekâtı'nda, Allahuekber Dağları'nda dondurucu soğukta vatan için "
                  "can veren kahraman askerlerimizi rahmet, minnet ve saygıyla anıyorum. Ruhları şad olsun."),
    "fethi_sekin": ("Şehit Polis Fethi Sekin", "Rahmet ve Minnetle Anıyoruz", "anma",
                    "5 Ocak 2017'de İzmir Adliyesi'ne yapılan terör saldırısında canı pahasına büyük bir katliamı önleyen "
                    "kahraman polisimiz Fethi Sekin'i rahmet ve minnetle anıyorum. Ruhu şad olsun."),
    "idlib": ("27 Şubat 2020 İdlib", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
              "27 Şubat 2020'de İdlib'deki hava saldırısında şehit olan kahraman askerlerimizi rahmet ve minnetle "
              "anıyorum. Ruhları şad olsun."),
    "aybuke_yalcin": ("Şehit Öğretmen Aybüke Yalçın", "Rahmet ve Minnetle Anıyoruz", "anma",
                      "9 Haziran 2017'de Batman Kozluk'taki terör saldırısında şehit olan öğretmenimiz Şenay Aybüke Yalçın'ı "
                      "rahmet ve minnetle anıyorum. Ruhu şad olsun."),
    "kiraz": ("Şehit Savcı Mehmet Selim Kiraz", "Rahmet ve Minnetle Anıyoruz", "anma",
              "31 Mart 2015'te İstanbul Adliyesi'nde teröristlerin şehit ettiği Cumhuriyet Savcımız Mehmet Selim Kiraz'ı "
              "rahmet ve minnetle anıyorum. Ruhu şad olsun."),
    "bingol": ("24 Mayıs 1993 Bingöl", "33 Şehidimizi Rahmet ve Minnetle Anıyoruz", "anma",
               "24 Mayıs 1993'te Bingöl-Elazığ karayolunda teröristlerin yolunu kesip şehit ettiği 33 askerimizi rahmet ve "
               "minnetle anıyorum. Ruhları şad olsun."),
    "kibris": ("20 Temmuz 1974 Kıbrıs", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
               "20 Temmuz 1974'te başlayan Kıbrıs Barış Harekâtı'nın yıl dönümünde şehitlerimizi rahmetle, gazilerimizi "
               "minnetle anıyorum."),
    "eren_bulbul": ("Eren Bülbül ve Ferhat Gedik", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
                    "11 Ağustos 2017'de Trabzon Maçka'da teröristlerin şehit ettiği 15 yaşındaki Eren Bülbül'ü ve Jandarma "
                    "Astsubay Ferhat Gedik'i rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "aktutun": ("3 Ekim 2008 Aktütün", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
                "3 Ekim 2008'de Hakkari Şemdinli'deki Aktütün Karakolu'na yapılan terör saldırısında şehit olan "
                "askerlerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "daglica": ("21 Ekim 2007 Dağlıca", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
                "21 Ekim 2007'de Hakkari Dağlıca'daki terör saldırısında şehit olan askerlerimizi rahmet ve minnetle "
                "anıyorum. Ruhları şad olsun."),
    "c130": ("11 Kasım 2025", "Uçak Kazası Şehitlerimizi Rahmetle Anıyoruz", "anma",
             "11 Kasım 2025'te Azerbaycan'dan dönerken düşen C-130 askeri uçağımızda şehit olan 20 askerimizi rahmet ve "
             "minnetle anıyorum. Ruhları şad olsun."),
    "besiktas": ("10 Aralık 2016 Beşiktaş", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
                 "10 Aralık 2016'da İstanbul Beşiktaş'taki terör saldırısında şehit olan polislerimizi ve "
                 "vatandaşlarımızı rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "kayseri": ("17 Aralık 2016 Kayseri", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
                "17 Aralık 2016'da Kayseri'de çarşı iznine çıkan askerlerimize yapılan terör saldırısında şehit olan "
                "kahramanlarımızı rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "pence_2024": ("12 Ocak 2024 Pençe-Kilit", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "12 Ocak 2024'te Pençe-Kilit Harekâtı bölgesinde teröristlerle çıkan çatışmada şehit olan 9 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "gara": ("Gara Şehitlerimiz", "Rahmet ve Minnetle Anıyoruz", "anma",
     "Şubat 2021'de Irak'ın kuzeyindeki Gara'da teröristlerin şehit ettiği, aralarında asker ve polislerimizin olduğu 13 vatandaşımızı rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "merasim": ("17 Şubat 2016 Ankara", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "17 Şubat 2016'da Ankara Merasim Sokak'ta askeri servis araçlarına yapılan terör saldırısında şehit olanları rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "bitlis": ("4 Mart 2021 Bitlis", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "4 Mart 2021'de Bitlis Tatvan'daki helikopter kazasında şehit olan Korgeneral Osman Erbaş ve 10 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "dumlupinar": ("4 Nisan 1953 Dumlupınar", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "4 Nisan 1953'te Çanakkale Boğazı'nda batan Dumlupınar denizaltımızın 81 şehidini ve tüm deniz şehitlerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "senoba": ("31 Mayıs 2017 Şırnak", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "31 Mayıs 2017'de Şırnak Şenoba'daki helikopter kazasında şehit olan Tümgeneral Aydoğan Aydın ve 12 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "metan": ("6 Temmuz 2025 Pençe-Kilit", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "6 Temmuz 2025'te Pençe-Kilit Harekâtı bölgesindeki bir mağarada metan gazından etkilenerek şehit olan 12 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "silvan": ("14 Temmuz 2011 Silvan", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "14 Temmuz 2011'de Diyarbakır Silvan'daki terör saldırısında şehit olan 13 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "cizre": ("26 Ağustos 2016 Cizre", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "26 Ağustos 2016'da Şırnak Cizre'de bomba yüklü araçla yapılan terör saldırısında şehit olan polislerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "afyon": ("5 Eylül 2012 Afyonkarahisar", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "5 Eylül 2012'de Afyonkarahisar'daki mühimmat deposu patlamasında şehit olan 25 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "daglica_2015": ("6 Eylül 2015 Dağlıca", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "6 Eylül 2015'te Hakkari Dağlıca'daki terör saldırısında şehit olan 16 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "igdir": ("8 Eylül 2015 Iğdır", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "8 Eylül 2015'te Iğdır'da polis aracına yapılan terör saldırısında şehit olan 13 polisimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
    "cukurca": ("19 Ekim 2011 Çukurca", "Şehitlerimizi Rahmet ve Minnetle Anıyoruz", "anma",
     "19 Ekim 2011'de Hakkari Çukurca'daki terör saldırılarında şehit olan 24 askerimizi rahmet ve minnetle anıyorum. Ruhları şad olsun."),
}
SPECIAL_DAY_THEMES = {
    "gs": ((168, 20, 40), (92, 8, 24), (253, 185, 18)),  # top colour, bottom colour, accent
    "din": ((10, 72, 56), (4, 30, 26), (224, 184, 92)),
    "milli": ((200, 16, 46), (110, 6, 22), (255, 255, 255)),
    "anma": ((40, 40, 44), (8, 8, 10), (210, 210, 210)),
    "ozel": ((48, 46, 120), (18, 16, 54), (255, 205, 120)),
}


SPECIAL_DAY_SHORT = {
    "mac": "Bugün maç günü 🦁💛❤️",  # first caption line (user: "altına kandiliniz kutlu olsun yazarsın")
    "cuma": "Hayırlı Cumalar 🕌", "regaip": "Kandiliniz kutlu olsun 🌙", "mirac": "Kandiliniz kutlu olsun 🌙", "berat": "Kandiliniz kutlu olsun 🌙",
    "mevlid": "Kandiliniz kutlu olsun 🌙", "kadir": "Kadir Geceniz kutlu olsun 🌙", "uc_aylar": "Üç aylarınız hayırlı olsun 🌙",
    "ramazan": "Hayırlı Ramazanlar 🌙", "ramazan_bayrami": "Bayramınız kutlu olsun 🌙", "kurban_bayrami": "Bayramınız kutlu olsun 🌙",
    "hicri_yilbasi": "Hicri yeni yılınız kutlu olsun 🌙", "mekke_fethi": "Mekke'nin fethi kutlu olsun 🕋",
    "adana_kurtulus": "Adana'mızın kurtuluşu kutlu olsun 🇹🇷",
    "nevruz": "Nevruz Bayramınız kutlu olsun 🌷",
    "istanbul_fethi": "İstanbul'un fethi kutlu olsun 🇹🇷",
    "malazgirt": "Malazgirt Zaferi ve Büyük Taarruz kutlu olsun 🇹🇷",
    "kktc": "KKTC'nin kuruluş yıl dönümü kutlu olsun 🇹🇷",
    "10_kasim": "🇹🇷 Saygıyla anıyoruz", "istiklal_marsi": "🇹🇷 Rahmetle anıyoruz",
    **{key: "🇹🇷 Rahmet ve minnetle anıyoruz" for key in MARTYR_DAYS},
}
# Image search words per day (greeting pictures with text on them, as the user asked)
SPECIAL_DAY_QUERY = {
    "cuma": "Hayırlı Cumalar resimli mesajlar", "regaip": "Regaip Kandili resimli mesajlar", "mirac": "Miraç Kandili resimli mesajlar",
    "berat": "Berat Kandili resimli mesajlar", "mevlid": "Mevlid Kandili resimli mesajlar",
    "kadir": "Kadir Gecesi resimli mesajlar", "uc_aylar": "Üç aylar resimli mesajlar",
    "ramazan": "Hoş geldin Ramazan resimli mesajlar", "ramazan_bayrami": "Ramazan Bayramı resimli mesajlar",
    "kurban_bayrami": "Kurban Bayramı resimli mesajlar", "hicri_yilbasi": "Hicri yılbaşı resimli mesajlar",
}


def new_year_card(year: int) -> tuple[bytes, str] | None:
    """The fireworks photo in the state folder with the new year written on it (user 2026-12-31, every year)."""
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw
        image = Image.open(os.path.join(os.path.dirname(_special_state_path()), "ozel-gun", "yilbasi-zemin.jpg")).convert("RGB")
        draw = ImageDraw.Draw(image)
        middle = image.width // 2
        for text, y, size, colour in ((str(year), 230, 330, (255, 205, 90)), ("Mutlu Yıllar", 455, 104, (255, 255, 255))):
            draw.text((middle, y), text, font=_card_font(size), fill=colour, anchor="mm", stroke_width=5, stroke_fill=(40, 15, 0))
        output = BytesIO()
        image.save(output, format="JPEG", quality=93)
        return output.getvalue(), "image/jpeg"
    except (ImportError, OSError):
        return None


def special_day_caption(key: str) -> str:
    title, subtitle, _, caption = SPECIAL_DAY_TEXT[key]
    return f"{SPECIAL_DAY_SHORT.get(key, title + ' ' + subtitle)}\n\n{caption}"


SPECIAL_DAY_WORDS = {
    "cuma": ["cuma"], "regaip": ["regaip", "regaib"], "mirac": ["mirac"], "berat": ["berat"],
    "mevlid": ["mevlid", "mevlit"], "kadir": ["kadir"], "uc_aylar": ["uc ay", "uc-ay", "ucay"],
    "ramazan": ["ramazan"], "ramazan_bayrami": ["ramazan", "bayram"], "kurban_bayrami": ["kurban"],
    "hicri_yilbasi": ["hicri"],
}


def _ascii_fold(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("İ", "i").replace("I", "ı").lower()
    return text.translate(str.maketrans("çğıöşüâî", "cgiosuai"))


# 2026-12-22 kullanici: "Siyasileri koyma" - ozel gun gorsellerinde siyasetci/yonetici fotografi olmasin
POLITICIAN_PICTURE_RE = re.compile(r"baskan|bakan|milletvekil|\bvali|kaymakam|\b(chp|mhp|akp|dem|iyi|ak) ?parti|\b(chp|mhp|akp)\b|"
                                   r"erdogan|bahceli|ozgur ozel|imamoglu|yavas|kilicdaroglu|tbmm|siyas|lider")


def internet_greeting_image(key: str) -> tuple[bytes, str] | None:
    """A greeting picture for the day from the web (Bing image search), else None (our own card is used).
    Only reasonably large JPEG/PNG/WEBP pictures; one of the top few at random."""
    title, subtitle, _, _ = SPECIAL_DAY_TEXT[key]
    query = SPECIAL_DAY_QUERY.get(key, f"{title} {subtitle} resimli mesajlar")
    try:
        page = requests.get("https://www.bing.com/images/search", params={"q": query, "form": "HDRSC2", "first": 1},
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
                                     "Accept-Language": "tr-TR,tr;q=0.9"}, timeout=25).text
    except Exception as exc:
        log(f"greeting image search failed ({type(exc).__name__})")
        return None
    # Each result carries the picture (murl), its page (purl) and title (t); keep only pictures whose
    # address, page or title names the day (a brand logo for "cuma" came up on 2026-12-10)
    words = SPECIAL_DAY_WORDS.get(key) or [_ascii_fold(title.split()[0])]
    named = all if key == "mac" else any  # a match picture must come from a story naming both teams
    urls = []
    for raw in re.findall(r'\bm="(\{.*?\})"', page):
        try:
            item = json.loads(html.unescape(raw))
        except ValueError:
            continue
        url = str(item.get("murl") or "")
        where = _ascii_fold(f"{url} {item.get('purl', '')} {item.get('t', '')}")
        if url.startswith("http") and url not in urls and not is_adult(where) and not POLITICIAN_PICTURE_RE.search(where.replace("-", " ")) and any(word in where for word in words) and key != "mac":
            urls.append(url)
    # First choice (user's "internetten ... üzerinde söz yazan görsel"): the share picture of Turkish news
    # articles listing greeting messages for the day (Bing News RSS); Bing's image search often returns
    # unrelated pictures from a server, so it only fills in after those
    article_pictures = []
    try:
        feed = requests.get("https://www.bing.com/news/search", params={"q": query.replace("resimli mesajlar", "mesajları resimli"),
                            "format": "rss", "mkt": "tr-TR", "setlang": "tr"},
                            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36",
                                     "Accept-Language": "tr-TR,tr;q=0.9"}, timeout=25).text
        for item in re.findall(r"<item>(.*?)</item>", feed, re.S)[:10]:
            item_title = html.unescape((re.search(r"<title>(.*?)</title>", item, re.S) or [None, ""])[1])
            link = html.unescape((re.search(r"<link>(.*?)</link>", item, re.S) or [None, ""])[1])
            target = re.search(r"[?&]url=([^&]+)", link)
            article = requests.utils.unquote(target.group(1)) if target else link
            if not named(word in _ascii_fold(f"{item_title} {article}") for word in words):
                continue
            if key == "mac":  # last season's story of the same match shows the old squad or score
                date = re.search(r"<pubDate>(.*?)</pubDate>", item)
                if not date or time.time() - email.utils.parsedate_to_datetime(date[1]).timestamp() > 7 * 86400:
                    continue
            if POLITICIAN_PICTURE_RE.search(_ascii_fold(f"{item_title} {article}").replace("-", " ")):
                continue
            picture = page_image(article)
            if picture and picture not in article_pictures:
                article_pictures.append(picture)
            if len(article_pictures) >= 5:
                break
    except Exception as exc:
        log(f"greeting article search failed ({type(exc).__name__})")
    random.shuffle(article_pictures)
    image_results = urls[:12]
    random.shuffle(image_results)
    candidates = article_pictures + image_results
    try:
        from io import BytesIO
        from PIL import Image
    except ImportError:
        return None
    for url in candidates:
        try:
            data, content_type = download_image_bytes(url)
            with Image.open(BytesIO(data)) as picture:
                width, height = picture.size
                kind = (picture.format or "").upper()
            if kind not in ("JPEG", "PNG", "WEBP") or min(width, height) < 400:
                continue
            log(f"greeting picture found on the web: {urlparse(url).netloc}")
            return data, {"PNG": "image/png", "WEBP": "image/webp"}.get(kind, "image/jpeg")
        except Exception:
            continue
    log("no suitable greeting picture on the web; using our own card")
    return None


def _nth_sunday(year: int, month: int, n: int) -> dt.date:
    day = dt.date(year, month, 1)
    day += dt.timedelta(days=(6 - day.weekday()) % 7)
    return day + dt.timedelta(weeks=n - 1)


MARTYR_RE = re.compile(r"\bşehit\s+(oldu|düştü|edildi|verdik)|\bşehid(imiz|lerimiz|i)\b|\bşehit\s+(asker|polis|jandarma|uzman|er|astsubay|subay|bekçi|olan)", re.I)
MARTYR_SKIP_RE = re.compile(r"yıl\s*dönüm|anma\s+töreni|anıldı|anılıyor|mezar|kabr|vefa|yıllar\s+önce|cenaze|"
                            # 2026-12-22: ayni olayin takip haberleri ve tarihi anmalar aninda paylasilmasin
                            r"yıl\s+önce|\b\d{1,2}(?!\d)\W?\w{0,4}\s+yılında|\banma\b|\banıyor|\bandı\b|rahmetle|şehit\s+(yakın|aile|anne|baba|eş)|uğurlan|son\s+yolculu|"
                            r"toprağa\s+veril|defnedil|baba\s+oca|dava|duruşma|mahkeme|iddianame|sanık|sarıkamış|çanakkale|kurtuluş\s+savaşı|"
                            r"15\s+temmuz|kore\b|kıbrıs\s+barış|film", re.I)
MARTYR_LINE = "🇹🇷 Şehitlerimize Allah'tan rahmet, ailelerine ve milletimize başsağlığı diliyoruz."


# User 2026-12-13: martyrs must be Turkish soldiers or police only
MARTYR_FORCE_RE = re.compile(r"\b(asker|askerimiz|askerlerimiz|mehmetçik|tsk|jandarma|polis|polisimiz|polislerimiz|emniyet|"
                             r"komando|uzman\s+çavuş|astsubay|subay|teğmen|yüzbaşı|binbaşı|piyade|er\b|bekçi|güvenlik\s+korucusu)", re.I)
MARTYR_FOREIGN_RE = re.compile(r"\b(gazze|filistin|batı\s+şeria|lübnan|israil|iran|suriyeli|azerbaycan|keşmir|pakistan|afganistan|ukrayna|rusya)", re.I)
MARTYR_TURK_RE = re.compile(r"mehmetçik|tsk|türk\s+(asker|polis)|askerimiz|polisimiz|kahraman|msb|milli\s+savunma|emniyet\s+genel", re.I)


def _tells_past_year(text: str) -> bool:
    """"22 Aralık 2015 günü şehit olan ..." is a remembrance, not breaking news."""
    now = dt.datetime.now(TR_TZ)
    years = [int(y) for y in re.findall(r"\b\d{1,2}\s+(?:ocak|şubat|mart|nisan|mayıs|haziran|temmuz|ağustos|eylül|ekim|kasım|aralık)\s+"
                                        r"((?:19|20)\d\d)", text, re.I)]
    return any(y < now.year - (1 if now.month == 1 else 0) for y in years)


# 2026-12-23: "Şehit Er Emin Polat Sokak" adresi yuzunden Kars'taki silahli saldiri sehit haberi sanildi. Kullanici: "asker polis olarak
# şehit paylaşsın; köprü, cadde, sokak, okul, cami ismi de şehit ismi olabilir" -> yer adindaki "Şehit ..." sayilmaz
_PLACE_NOUN = (r"(?:sokak|sokağ|cadde|bulvar|mahalle|okul|ilkokul|ortaokul|lise|üniversite|fakülte|yerleşke|kampüs|park|bahçe|koru|plaj|köprü|viyadü|tünel|baraj|"
               r"gölet|kışla|karakol|merkezi|hastane|cami|mescid|mescit|kavşa|stad|meydan|tesis|apartman|yurdu|lojman|site|kütüphane|durağ|geçid|geçit|"
               r"havaliman|havaalan|salon|orman|çeşme|otogar|terminal|istasyon|anıt|müze|kreş|kurs|çarşı|sahası|köyü|yolu)")
_NAME_WORD = r"(?:(?!(?i:oldu|düştü|edildi|verdik|olan|sayısı|haberi)\b)[(\"“]?[A-ZÇĞİÖŞÜ][\w.'’\-]*[)\"”]?|er|onbaşı|çavuş|uzman|polis|asker|memuru|öğretmen)"
_MARTYR_PLACE_RE = re.compile(
    r"\b(?:[Şş]ehit(?:ler)?|ŞEHİT(?:LER)?)\s+(?:"
    # "Şehit Er Emin Polat Sokak", "ŞEHİT POLİS ALİ KAYA KÖPRÜSÜ": yer sozu de buyuk harfle baslar
    r"(?:" + _NAME_WORD + r"\s+){0,8}?(?:(?=[A-ZÇĞİÖŞÜ])(?:" + "|".join(
        w[0].replace("i", "İ").upper() + w[1:] + "|" + w.replace("i", "İ").replace("ı", "I").upper()
        for w in _PLACE_NOUN[3:-1].split("|")) + r")\w*|Sk\.|Sok\.|Cd\.|Cad\.|Mah\.|Blv\.)"
    # "Şehit Polis Ali Kaya'nın adı verilen köprü", "... adını taşıyan okul"
    r"|(?:" + _NAME_WORD + r"\s+){1,8}?(?:ad|ism)[ıi]\w*\s+(?:veril|taşı)\w*"
    # tamami kucuk harfle yazilmis adres
    r"|(?:(?!oldu|düştü|edildi|verdik|olan|sayısı)[a-zçğıöşü]+\s+){1,5}?(?:sokak|sokağ|cadde|bulvar|mahallesi|köprüsü|okulu|ilkokulu|ortaokulu|lisesi|camii|camisi|parkı|bahçesi|karakolu|merkezi)\w*)")


def is_martyr_news(story: "Story") -> bool:
    """Fresh news of Turkish soldiers/police martyred (user 2026-12-10/13: post at once, timers off)."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}")
    text = _MARTYR_PLACE_RE.sub(" ", text)
    if not (MARTYR_RE.search(text) and is_turkish(story)) or MARTYR_SKIP_RE.search(text) or _tells_past_year(text):
        return False
    if not MARTYR_FORCE_RE.search(text):
        return False
    if MARTYR_FOREIGN_RE.search(text) and not MARTYR_TURK_RE.search(text):
        return False
    return bool(MARTYR_TURK_RE.search(text)) or is_turkey_related(text.lower())


# User 2026-12-13: explosion news goes out at once too (no waiting list)
EXPLOSION_RE = re.compile(r"\b(patlama|patlamada|patlamanın|patladı|patlayıcı|infilak|bomba(lı)?\s+(saldırı|yüklü|imha|patla)|"
                          r"bombalı|canlı\s+bomba|tüp\s+patla|doğalgaz\s+patla|maden\s+ocağında\s+patla)", re.I)
EXPLOSION_SKIP_RE = re.compile(r"\b(fiyat|satış|talep|nüfus|kahkaha|gol\b|kredi|enflasyon|piyasa|borsa|yıl\s*dönüm|anma\b|anma\s+tören|dava\b|"
                               r"duruşma|mahkeme|iddianame|yıllar\s+önce|yeniden\s+gündem|film|dizi\b|oyun\b)", re.I)


# User 2026-12-13: attack news (school attacks first) goes out at once too
ATTACK_RE = re.compile(r"\b(saldırı|saldırıda|saldırısı|saldırısında|saldırgan|saldırdı|saldıran|silahlı|silahla|kurşunla|"
                       r"ateş\s+aç|bıçakla|bıçaklı|bıçaklandı|baltalı|satırlı|pompalı|tüfekle|rehine|katliam|kanlı\s+baskın|"
                       r"linç|darp\s+ed|darbedildi|dövüldü|vuruldu|vurularak)", re.I)
ATTACK_SKIP_RE = re.compile(r"\b(siber|sözlü|söz\s*lü|hakaret|eleştiri|kampanya|maç|gol\b|forvet|hücum|ataklar|fiyat|borsa|"
                            r"yıl\s*dönüm|anma\b|anma\s+tören|dava\b|duruşma|mahkeme|iddianame|karar\s+çıktı|hapis\s+cezası|"
                            r"yıllar\s+önce|yeniden\s+gündem|film|dizi\b|oyun\b|tatbikat)", re.I)
SCHOOL_RE = re.compile(r"\b(okul|okulda|okulun|okula|lise|lisede|ortaokul|ilkokul|üniversite|kampüs|sınıf|öğrenci|öğretmen|"
                       r"müdür\s+yardımcısı|okul\s+müdürü)", re.I)


# 2026-12-23 kullanici: "tum patlamalari da aniden paylas" (bomba, tup, dogalgaz, maden, fabrika ...). Mecazi "patlama" ve olay sonrasi haberler degil.
_BLAST_RE = re.compile(
    r"\bpatlama(?:da|nın|ya|sı|sında|sının|lar|larda|dan|yla)?\b|\b(?:infilak|bombalı|canlı\s+bomba)|\bel\s+bombası\w*\s+(?:\w+\s+)?(?:patla|atıl|attı|saldırı)|\bbomba\s+(?:patla|yüklü|düzenek|saldırı)|"
    r"\b(?:tüp|tüpü|bomba|bombası|gaz|doğalgaz|kazan|kazanı|kombi|mayın|mühimmat|dinamit|havai\s+fişek|tank|tanker|tankı|trafo|batarya|bataryası|akü|patlayıcı|"
    r"düzenek|jeneratör|depo|deposu|fabrika|maden)\w*\s+(?:\w+\s+)?patla(?:dı|yınca|yan|ması|masıyla)\w*", re.I)
_BLAST_NOT_RE = re.compile(
    r"\b(?:fiyat|satış|talep|nüfus|kahkaha|gol|kredi|enflasyon|piyasa|borsa|ilgi|öfke|sevinç|rekor|turizm|ihracat|yatırım|teknoloji|yapay\s+zek[aâ]|güneş|yıldız|"
    r"süpernova|gama|ışın|duygu|trafik|siparişi?|başvuru|vaka|grip|salgın|sivilce|lastik|lastiği|tatil|rezervasyon|kira|konut|bilet|izlenme|takipçi)\w*\s+(?:\w+\s+)?(?:patlama|patladı)|"
    r"\b(?:skandal|olay|bomba)\s+(?:transfer|iddia|açıklama|itiraf|haber|gibi)|\bbomba\s+patlat|\bpatlama\s+(?:yaptı|yapan|yapacak|yapıyor)|\b(?:kupa|lig|sezon|maç)\w*\s+(?:\w+\s+)?patlama|\b(?:film|dizi|oyun|tatbikat|kontrollü\s+(?:olarak\s+)?patla)\w*", re.I)
_BLAST_AFTER_RE = re.compile(
    r"\b(?:yıl\s*dönüm|anma|anıldı|dava|duruşma|mahkeme|iddianame|ceza|tutuklan|ifadesi|rapor|önlem|tedbir|yıllar\s+önce|toprağa|cenaze|taziye|"
    r"yeniden\s+gündem|kınadı|taburcu|bilirkişi|ele\s+geçir|bulundu|yakalandı|gözaltı|imha|olağan\s+şüpheli|soruşturma)", re.I)


# Curiosity / experiment / show clips are not news of an explosion (2026-12-23: bomb thrown into water "to see what happens").
_BLAST_CLIP_RE = re.compile(
    r"tepki\w*\s+ver|merak\s+ed|merak\w*\s+gider|dene(?:y|me)\s+(?:yap|ama[çc])|denemek\s+i[çc]in|"
    r"(?:suya|havuza)\s+at(?:ıl|ar|t|an)|hava(?:i)?\s+fişek\s+gösteri|\bşaka\b|challenge", re.I)


def checker_says(story: "Story", kind: str) -> str:
    """User (2026-12-23): "yanlis haber paylasilmasin". Asks the checker on the card (three free models vote) whether the
    story really is what the rule took it for: "evet", "hayir", "bilinmiyor"; "yok" when there is no checker (other hosts)."""
    base = os.getenv("NEWS_CHECKER_URL") or re.sub(r":\d+/?$", ":8792", os.getenv("IG_READER_URL", ""))
    if not base:
        return "yok"
    try:
        reply = requests.post(f"{base}/denetle", json={"tur": kind, "baslik": story.title, "ozet": story.summary}, timeout=130)
        reply.raise_for_status()
        verdict = reply.json()
    except Exception as exc:
        log(f"news checker unreachable ({type(exc).__name__}); the rules decide alone")
        return "yok"
    if verdict.get("karar") != "evet":
        log(f"news checker: {kind}={verdict.get('karar')}; source={story.source}; reason={verdict.get('neden')}")
    return str(verdict.get("karar"))


def checked(stories: list["Story"], kind: str, limit: int = 4) -> list["Story"]:
    """Only the stories the checker confirms go out at once; the others stay in the normal queue."""
    return [story for story in stories[:limit] if checker_says(story, kind) in ("evet", "yok")]


def is_explosion_now(story: "Story") -> bool:
    """A fresh real explosion anywhere (bomb, gas, mine, factory ...): posted at once."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}")
    if not is_turkish(story) or _BLAST_AFTER_RE.search(story.title) or _BLAST_NOT_RE.search(text) or _BLAST_CLIP_RE.search(story.title) or _tells_past_year(text):
        return False
    return bool(_BLAST_RE.search(story.title) or (_BLAST_RE.search(text) and re.search(r"patla|bomba|infilak", story.title, re.I)))


def is_attack_news(story: "Story") -> bool:
    """A fresh physical attack (armed, knife, terror, school ...) reported in Turkish."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}")
    return bool(ATTACK_RE.search(text)) and not ATTACK_SKIP_RE.search(text) and is_turkish(story)


def is_school_attack(story: "Story") -> bool:
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}")
    return is_attack_news(story) and bool(SCHOOL_RE.search(text))


# 2026-12-23 kullanici: "Okul saldirilari da olursa hemen paylas". Olay okulda ya da ogretmen/ogrenciye yonelik olmali; yer adi
# ("Şehit ... Okulu Caddesi"), savas haberi ve olay sonrasi haberler (onlem, protesto, tutuklama) hemen paylasilmaz.
_SCHOOL_PLACE_RE = re.compile(
    r"\b(?:(?:ana|ilk|orta)?okul|lise|kreş|kampüs|üniversite|fakülte|yurt|yurd)(?:u|un|unda|una|undaki|unun|da|daki|a|ta|taki|si|sin|sinde|sine|sindeki|sinin|de|deki|ye|"
    r"nda|nın|ün|ünde|üne|ündeki|te|teki|e|ı|ında|ına|larında|lerinde)?\b|\bsınıf(?:ta|ında|ındaki)\b|\bokul\s+(?:müdür|bahçe|çıkış|önü|kantin|servis)|"
    r"\böğretmen(?:e|i|ine|ini|in|inin|ler[ei])?\b|\bokul\s+saldırı", re.I)
_SCHOOL_HIT_RE = re.compile(
    r"\b(?:silahlı\s+saldır|bıçaklı\s+saldır|baltalı|satırlı|pompalı|ateş\s+aç|bıçakla|kurşun|tüfekle|silahla|rehine|katliam(?!\s+gibi)|okul\s+saldırı|"
    r"saldırıya\s+uğra|saldırdı|saldırı\s+düzenle|vuruldu|vurularak|vurdu|öldürüldü|bomba|molotof)|\bsaldırı\b", re.I)
_SCHOOL_AFTER_RE = re.compile(
    r"\b(?:önlem|tedbir|genelge|protesto|eylem|iş\s+bırak|tutuklan|ifadesi|iddianame|dava|duruşma|ceza|tatbikat|eğitimi|seminer|kınadı|kınama|"
    r"taziye|toprağa|cenaze|anıldı|anma|yıl\s*dönüm|rapor|istatistik|araştırma|deprem|köpek|arı\s+saldırı|maç)", re.I)
_SCHOOL_WAR_RE = re.compile(r"\b(?:gazze|filistin|batı\s+şeria|israil|lübnan|ukrayna|rusya|rus|sudan|yemen|suriye|hava\s+saldırı|bombardıman|füze|iha\b|dron)", re.I)
_SCHOOL_STREET_RE = re.compile(r"\b(?:okul|okulu|lise|lisesi|öğretmen|öğretmenler|üniversite)\s+(?:sokak|sokağ|cadde|mahalle|bulvar|mezun)\w*", re.I)


def is_school_attack_now(story: "Story") -> bool:
    """A fresh armed/knife/violent attack at a school or on a teacher: posted at once."""
    text = _SCHOOL_STREET_RE.sub(" ", unicodedata.normalize("NFC", f"{story.title} {story.summary}"))
    text = _MARTYR_PLACE_RE.sub(lambda m: " okulunda " if re.search(r"(?i)(okul|lise)\w*$", m.group(0)) else " ", text)
    if not is_turkish(story) or _SCHOOL_AFTER_RE.search(story.title) or _SCHOOL_WAR_RE.search(text) or _tells_past_year(text):
        return False
    if ATTACK_SKIP_RE.search(text):
        return False
    # Okul ve saldiri ayni cumlede gecmeli
    return any(_SCHOOL_PLACE_RE.search(part) and _SCHOOL_HIT_RE.search(part) for part in re.split(r"(?<=[.!?])\s+|\n", text))


# User (2026-12-24): "Adana'da silahli kursunlama vs haberleri gorursen paylas hemen" (shared 3h15m at-once timer).
# No video needed. The event must be new and in Adana; trials, arrests, seized guns and people merely from Adana are not.
_ADANA_RE = re.compile(r"\badana(?!l[ıiI]|spor|\s+demirspor)|\b(?:seyhan|yüreğir|sarıçam|çukurova|ceyhan|kozan|pozantı|karaisalı|tufanbeyli|saimbeyli)\b", re.I)
_ADANA_PAGE_RE = re.compile(r"instagram\.com/[^/\s]*(?:adana|01\b|kiniktv)|x\.com/[^/\s]*adana|adana", re.I)
_SHOOTING_RE = re.compile(
    r"\bsilahlı\s+(?:saldır|kavga|çatışma|soygun|baskın|gasp)|\bsilah(?:la|lı)\b[^.!?\n]{0,60}\b(?:vur|yaral|öldür|saldır|ateş|tara|rehin)|\bsilahlar\s+(?:konuştu|çekildi)|"
    r"\bkurşun(?:la(?:dı|ndı|nan|nma|yan|yıp|yarak|ma\b)|\s+(?:yağ|sık|isabet)|ların\s+hedefi|\s+yağmuru)|\bateş\s+(?:aç|et(?:ti|en|tiler))|\b(?:tabanca|pompalı|tüfek|kalaşnikof|av\s+tüfeği)\w*[^.!?\n]{0,60}"
    r"\b(?:vur|yaral|öldür|saldır|ateş|tara)|\bvurul(?:du|an|arak|muş)|\bvurarak\s+öldür|\bçapraz\s+ateş", re.I)
_SHOOTING_AFTER_RE = re.compile(
    r"\b(?:dava|duruşma|mahkeme|iddianame|müebbet|hapis|yıl\s*dönüm|anma\b|anıldı|yıllar\s+önce|tatbikat|ele\s+geçir|cenaze|toprağa|"
    r"taburcu|film|dizi\b|oyun\b|maç\b|gol\b)", re.I)


# User (2026-12-24): "is yeri kursunlama, silahli saldiri, oldurme vs": killings in Adana with any weapon, and shops or
# workplaces shot at anywhere in Turkey
_KILLING_RE = re.compile(r"\bcinayet|\böldürül(?:dü|en|müş)|\böldürdü|\bkatle(?:tti|dildi|dilen)|\bcanice|\bbıçakla(?:narak|yarak|dı|ndı|nan)|\binfaz\s+ed", re.I)
_WORKPLACE_RE = re.compile(
    r"\b(?:iş\s*yeri|dükk[aâ]n|kuaför|berber|market|bakkal|kafe|kahvehane|kıraathane|restoran|lokanta|kebapçı|pastane|fırın|mağaza|galeri|"
    r"ofis|eczane|kuyumcu|büfe|çay\s+ocağı|oto\s+yıkama|akaryakıt|benzin\s+istasyon|fabrika|atölye|tamirhane|emlakçı|düğün\s+salonu|gece\s+kulübü|otel)\w*", re.I)
_ABROAD_RE = re.compile(r"\b(?:abd|amerika|almanya|fransa|ingiltere|hollanda|belçika|isveç|rusya|ukrayna|israil|gazze|suriye|irak|iran|"
                        r"meksika|brezilya|hindistan|pakistan|yunanistan|avustralya|kanada|teksas|new\s+york|londra|paris|berlin)\w*", re.I)


def is_workplace_shooting(story: "Story") -> bool:
    title, text = (unicodedata.normalize("NFC", part).replace("İ", "i").replace("I", "ı") for part in (story.title, f"{story.title}\n{story.summary}"))
    if not is_turkish(story) or _SHOOTING_AFTER_RE.search(title) or _tells_past_year(text) or _ABROAD_RE.search(text):
        return False
    return any(_WORKPLACE_RE.search(part) and _SHOOTING_RE.search(part) for part in re.split(r"(?<=[.!?])\s+|\n", text))


def is_adana_shooting(story: "Story") -> bool:
    title, text = (unicodedata.normalize("NFC", part).replace("İ", "i").replace("I", "ı") for part in (story.title, f"{story.title}\n{story.summary}"))
    if not is_turkish(story) or _SHOOTING_AFTER_RE.search(title) or _tells_past_year(text) or not (_SHOOTING_RE.search(text) or _KILLING_RE.search(text)):
        return False
    if _ADANA_RE.search(text):
        return True
    # Adana pages often leave the city out; then no other province may be named
    others = [name for name in TR_PROVINCES if name != "Adana" and re.search(r"\b" + name.replace("İ", "i").replace("I", "ı").lower() + r"(?:['’]|\b)", text.lower())]
    return bool(_ADANA_PAGE_RE.search(f"{story.source} {story.link}")) and not others


def is_explosion_news(story: "Story") -> bool:
    """A fresh real explosion reported in Turkish (figurative "fiyatlarda patlama" and old/court stories excluded)."""
    text = unicodedata.normalize("NFC", f"{story.title} {story.summary}")
    return bool(EXPLOSION_RE.search(text)) and not EXPLOSION_SKIP_RE.search(text) and is_turkish(story)


MATCH_CUPS = {"Super Lig": "Süper Lig", "Super Cup": "Süper Kupa", "Cup": "Türkiye Kupası",
              "Champions League": "Şampiyonlar Ligi", "Europa League": "Avrupa Ligi"}
# The calendar writes stadium names without Turkish letters
STADIUM_WORDS = {"Rams Global Stadyumu": "RAMS Park", "Chobani Stadyumu Fenerbahce Sukru Saracoglu Spor Kompleksi": "Chobani Stadyumu",
                 "Istanbul": "İstanbul", "Izmir": "İzmir", "Corum": "Çorum", "Sehir": "Şehir", "Diyarbakir": "Diyarbakır",
                 "Basaksehir": "Başakşehir", "Erdogan": "Erdoğan", "Stadium": "Stadyumu", "Stadi": "Stadı", "Mayis": "Mayıs",
                 "Caykur": "Çaykur", "Tupras": "Tüpraş", "Gursel": "Gürsel", "Athens": "Atina"}
_match_calendar = {"day": None, "text": ""}


def match_on(day: dt.date) -> tuple[dt.datetime, str, str, str] | None:
    """Galatasaray's match on a day (Turkey time): kick-off, teams, competition, stadium. User 2026-12-29: match days are
    posted like the special days. The calendar link is personal, so it lives in the state folder, not here."""
    folder = os.path.dirname(_special_state_path())
    copy = os.path.join(folder, "mac-takvim.ics")
    today = dt.date.today()
    if _match_calendar["day"] != today:
        try:
            with open(os.path.join(folder, "mac-takvim.txt"), encoding="utf-8") as file:
                link = file.read().strip()
        except OSError:
            return None
        try:
            reply = requests.get(link, timeout=20)
            reply.raise_for_status()
            text = reply.content.decode("utf-8")
            if "BEGIN:VEVENT" not in text:
                raise ValueError("empty calendar")
            _match_calendar.update(day=today, text=text)
            with open(copy, "w", encoding="utf-8") as file:
                file.write(text)
        except (requests.RequestException, ValueError, OSError) as exc:
            log(f"match calendar not refreshed ({type(exc).__name__}), using the last copy")
            try:
                with open(copy, encoding="utf-8") as file:
                    _match_calendar["text"] = file.read()
            except OSError:
                return None
    return parse_match(_match_calendar["text"], day)


def match_rival(teams: str) -> str:
    """The word Turkish news sites use for the other team: 'Gaziantep FK - Galatasaray' -> 'gaziantep'."""
    name = next((team for team in teams.split(" - ") if "galatasaray" not in team.lower()), teams)
    words = [w for w in _ascii_fold(name).split() if w not in ("fk", "fc", "sk", "cp", "as", "ac", "istanbul", "real")]
    word = words[0] if words else _ascii_fold(name)
    return "psg" if word == "paris" else word.removesuffix("spor") or word


def parse_match(text: str, day: dt.date) -> tuple[dt.datetime, str, str, str] | None:
    for event in re.sub(r"\r?\n[ \t]", "", text).split("BEGIN:VEVENT")[1:]:
        start = re.search(r"^DTSTART[^:\n]*:(\d{8}T\d{6})Z", event, re.M)
        teams = re.search(r"^SUMMARY[^:\n]*:(.+)$", event, re.M)
        if not start or not teams or re.search(r"^STATUS:CANCELLED|^SUMMARY.*(?:cancel|postpone|iptal|ertelen)", event, re.M | re.I):
            continue
        when = dt.datetime.strptime(start[1], "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc).astimezone(TR_TZ)
        if when.date() == day:
            cup = re.search(r"Turnuva: ([^\\\r\n]+)", event)
            name = cup[1].strip() if cup else ""
            place = re.search(r"^LOCATION[^:\n]*:(.+)$", event, re.M)
            stadium = place[1].strip().replace("\\", "") if place else ""
            for plain, turkish in STADIUM_WORDS.items():
                stadium = re.sub(rf"\b{plain}\b", turkish, stadium)
            return when, teams[1].strip().replace("\\", ""), MATCH_CUPS.get(name, name), stadium
    return None


def special_days_on(day: dt.date) -> list[str]:
    """Greetings due on a day (Turkey date), religious ones first."""
    keys = []
    if day.isoformat() in RELIGIOUS_DAYS:
        keys.append(RELIGIOUS_DAYS[day.isoformat()])
    if day.weekday() == 4:  # user 2026-12-10: every Friday "Hayırlı Cumalar" with a religious picture
        keys.append("cuma")
    if day.strftime("%m-%d") in EXTRA_DAYS:
        keys.append(EXTRA_DAYS[day.strftime("%m-%d")])
    if day.strftime("%m-%d") in FIXED_DAYS:
        keys.append(FIXED_DAYS[day.strftime("%m-%d")])
    if day == _nth_sunday(day.year, 5, 2):
        keys.append("anneler")
    if day == _nth_sunday(day.year, 6, 3):
        keys.append("babalar")
    return keys


def make_special_day_card(key: str) -> bytes | None:
    """Greeting card drawn locally (never AI-generated)."""
    try:
        from io import BytesIO
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    title, subtitle, theme, _ = SPECIAL_DAY_TEXT[key]
    top, bottom, accent = SPECIAL_DAY_THEMES[theme]
    width, height, margin = 1080, 1350, 90
    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)
    for y in range(height):
        mix = y / (height - 1)
        draw.line([(0, y), (width, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * mix) for i in range(3)))
    draw.rectangle([40, 40, width - 40, height - 40], outline=accent, width=4)
    draw.rectangle([56, 56, width - 56, height - 56], outline=accent, width=1)
    for size in (110, 96, 84, 72, 64):
        title_font = _card_font(size)
        lines = _wrap(draw, title, title_font, width - 2 * margin)
        if len(lines) <= 3:
            break
    sub_font = _card_font(60 if len(subtitle) < 25 else 48)
    sub_lines = _wrap(draw, subtitle, sub_font, width - 2 * margin)
    art = 300 if theme == "din" else 60
    block = art + len(lines) * int(size * 1.2) + 30 + len(sub_lines) * 72
    y0 = (height - block) // 2
    if theme == "din":
        # Crescent and small stars above the text (a mask, so no seam shows on the gradient)
        mask = Image.new("L", (width, height), 0)
        mdraw = ImageDraw.Draw(mask)
        cx, cy, r = width // 2, y0 + 120, 120
        mdraw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
        mdraw.ellipse([cx - r + 48, cy - r - 18, cx + r + 48, cy + r - 18], fill=0)
        image.paste(Image.new("RGB", (width, height), accent), (0, 0), mask)
        for sx, sy, st in ((cx + 150, cy - 90, 18), (cx - 190, cy - 50, 12), (cx + 200, cy + 80, 10), (cx - 140, cy + 120, 9)):
            draw.polygon([(sx, sy - st), (sx + st * 0.3, sy - st * 0.3), (sx + st, sy), (sx + st * 0.3, sy + st * 0.3),
                          (sx, sy + st), (sx - st * 0.3, sy + st * 0.3), (sx - st, sy), (sx - st * 0.3, sy - st * 0.3)], fill=accent)
    else:
        draw.line([(width // 2 - 160, y0 + 10), (width // 2 + 160, y0 + 10)], fill=accent, width=5)
    y = y0 + art + int(size * 0.6)
    for line in lines:
        draw.text((width // 2, y), line, font=title_font, fill=(255, 255, 255), anchor="mm")
        y += int(size * 1.2)
    y += 30
    for line in sub_lines:
        draw.text((width // 2, y), line, font=sub_font, fill=accent, anchor="mm")
        y += 72
    output = BytesIO()
    image.save(output, format="JPEG", quality=92)
    return output.getvalue()


def _special_state_path() -> str:
    return os.path.join(os.path.dirname(os.getenv("POSTED_URLS_FILE", "/state/posted-urls.json")) or ".", "special-days-posted.json")


def own_day_image(key: str) -> tuple[bytes, str] | None:
    """A picture the user supplied for this day, kept next to the state files."""
    folder = os.path.join(os.path.dirname(_special_state_path()), "ozel-gun")
    try:
        several = [name for name in os.listdir(folder) if re.fullmatch(rf"{key}-\d+\.jpg", name)]  # mac-1.jpg, mac-2.jpg ...
        name = random.choice(several) if several else f"{key}.jpg"
        with open(os.path.join(folder, name), "rb") as file:
            return file.read(), "image/jpeg"
    except OSError:
        return None


SPECIAL_DAY_GAP_SECONDS = 180


def post_special_day(session: str, h: dict[str, str], now: dt.datetime | None = None) -> bool:
    """Post today's greeting once (across all bots: the coordinator claim keeps it to one)."""
    if not SPECIAL_DAYS_ENABLED:
        return False
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(TR_TZ)
    if now.hour < SPECIAL_DAY_HOUR:
        return False
    path = _special_state_path()
    try:
        with open(path, encoding="utf-8") as file:
            done = json.load(file)
    except (OSError, ValueError):
        done = {}
    posted_any = sent = False
    keys = special_days_on(now.date())
    if "yilbasi" in keys:  # user 2026-12-31: the first thing shared at midnight
        keys.insert(0, keys.pop(keys.index("yilbasi")))
    match = match_on(now.date())
    if match and match[0] - dt.timedelta(hours=2) <= now < match[0]:  # user 2026-12-29: two hours before, never at midnight
        when, teams, cup, stadium = match
        SPECIAL_DAY_TEXT["mac"] = ("Maç Günü", f"{teams} {when:%H.%M}", "gs",
                                   f"⚽ {teams}\n" + (f"🏆 {cup}\n" if cup else "") + f"🕗 Saat {when:%H.%M}\n" + (f"🏟️ {stadium}\n" if stadium else "") + "\nBaşarılar Galatasaray!")
        rival = match_rival(teams)
        SPECIAL_DAY_WORDS["mac"], SPECIAL_DAY_QUERY["mac"] = ["galatasaray", rival], f"{teams} maçı"
        keys.insert(0, "mac")
    for key in keys:
        mark = f"{now.date().isoformat()}:{key}"
        if mark in done:
            continue
        if sent:  # user 2027-01-01: three greetings in 13 seconds, the middle one got 17 views instead of 60; space them out
            time.sleep(SPECIAL_DAY_GAP_SECONDS)
        title, subtitle, _, caption = SPECIAL_DAY_TEXT[key]
        reply = _coordinator("/bot/claim", {"bot": BOT_ROLE, "url": f"ozel-gun:{mark}", "title": f"ozel gun {mark}"})
        if reply is not None and reply[0] == 409 and reply[1].get("by") != BOT_ROLE:
            log(f"special-day greeting {mark} already posted by the {reply[1].get('by')} bot")
            done[mark] = time.time()
        else:
            caption = f"🎉 Hoş geldin {now.year}! 🎉\n\n{caption}" if key == "yilbasi" else special_day_caption(key)
            # Sehit gunlerinde internet aramasi siyasetci fotografi getiriyordu (2026-12-22 denemesi): once
            # kullanicinin koydugu resim (/state/ozel-gun/<gun>.jpg), yoksa kendi kartimiz
            # Mac gunu: once haber sitelerindeki guncel mac resmi (user 2026-12-29), yoksa secilmis Galatasaray resimleri
            found = (internet_greeting_image(key) if key == "mac" else new_year_card(now.year) if key == "yilbasi" else None) or own_day_image(key)
            # 2026-12-29 denemesi: "Mekke'nin Fethi" aramasi bir memurun fotografini getirdi; eklenen gunler hep kendi kartimizla
            if not found and SPECIAL_DAY_TEXT[key][2] not in ("anma", "milli", "gs") and key not in EXTRA_DAYS.values():
                found = internet_greeting_image(key) if os.getenv("SPECIAL_DAY_WEB_IMAGES", "true").lower() == "true" else None
            card = make_special_day_card(key) if not found else None
            recipients = excluded_recipients(session, h)
            if found or card:
                data, mime = found or (card, "image/jpeg")
                body = {"file": {"mimetype": mime, "data": base64.b64encode(data).decode("ascii"),
                                 "filename": "ozel-gun." + mime.split("/")[1].replace("jpeg", "jpg")}, "caption": caption}
                endpoint = "image"
            else:
                body = {"text": caption, "backgroundColor": "#0a4838", "font": 0}
                endpoint = "text"
            if recipients is not None:
                body["contacts"] = recipients
            result = requests.post(f"{WAHA_URL}/api/{session}/status/{endpoint}", headers=h, json=body, timeout=90)
            result.raise_for_status()
            log(f"posted special-day greeting: {mark}")
            sent = True
            done[mark] = time.time()
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            with open(path, "w", encoding="utf-8") as file:
                json.dump({k: v for k, v in done.items() if v > time.time() - 40 * 86400}, file)
        except OSError as exc:
            log(f"could not save special-day record ({type(exc).__name__})")
        posted_any = True  # user 2026-12-13: every greeting due today goes out now, none waits for the next poll
    return posted_any

def seconds_until_next_poll() -> float:
    """Seconds until the next scan minute (e.g. :00, :15, :30, :45) on the wall clock."""
    now = dt.datetime.now(dt.timezone.utc)
    for hour_offset in (0, 1):
        base = now.replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=hour_offset)
        for minute in sorted(POLL_AT_MINUTES):
            candidate = base + dt.timedelta(minutes=minute)
            if candidate > now:
                return (candidate - now).total_seconds()
    return 900.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--feeds-file", default=os.getenv("FEEDS_FILE", "feeds.txt"))
    parser.add_argument("--loop", action="store_true", default=os.getenv("NEWS_LOOP", "false").lower() == "true")
    parser.add_argument("--interval", type=int, default=int(os.getenv("NEWS_POLL_SECONDS", "60")))
    args = parser.parse_args()
    if args.loop:
        if POLL_AT_MINUTES:
            log(f"scanning at minutes {POLL_AT_MINUTES} of every hour, like the other bots")
        else:
            next_poll = time.monotonic()
        while True:
            if POLL_AT_MINUTES:
                time.sleep(seconds_until_next_poll())
            try:
                main_once(args)
            except Exception as exc:
                log(f"poll failed; next poll remains scheduled ({type(exc).__name__}: {exc})")
            if not POLL_AT_MINUTES:
                next_poll = max(next_poll + max(1, args.interval), time.monotonic())
                time.sleep(max(0, next_poll - time.monotonic()))
    return main_once(args)


def main_once(args: argparse.Namespace) -> int:
    global _jitter_done
    _jitter_done = False  # one random wait per poll, before the first post attempt
    session = os.getenv("WAHA_SESSION", "default")
    if args.dry_run:
        h = {}
    else:
        if os.getenv("WAHA_STATUS_ENABLED", "false").lower() != "true":
            log("publishing disabled; enable only after settings are reviewed")
            return 0
        h = headers()
        try:
            ensure_session(session, h)
        except Exception as exc:
            log(f"WhatsApp session not ready; skipping this poll ({exc})")
            return 0
        # 2026-12-28 kullanici: "her yerden simdilik haber durumunu durdur"; dosya silinince haber surer.
        # 2026-12-29 kullanici: "Bunlari paylasacaksin iste": ozel gunler durdurmada da paylasilir
        if os.path.exists(os.getenv("PAUSE_FILE", "/state/DURDUR")):
            log("news paused by the user (DURDUR); only special days are posted")
            if my_turn(last_post_from_state(os.getenv("POSTED_URLS_FILE", "/state/posted-urls.json"))):
                try:
                    post_special_day(session, h)
                except Exception as exc:
                    log(f"special-day greeting failed; trying again next poll ({type(exc).__name__}: {exc})")
            return 0
    feed_urls = get_feed_urls() if not args.feeds_file else None
    if args.feeds_file and os.path.exists(args.feeds_file):
        try:
            with open(args.feeds_file, encoding="utf-8") as file:
                feed_urls = [line.strip() for line in file if line.strip().startswith(("http://", "https://")) and not line.lstrip().startswith("#")]
        except OSError as exc:
            log(f"local feeds file unreadable ({type(exc).__name__}); using the online list")
            feed_urls = get_feed_urls()
    elif args.feeds_file and not os.path.exists(args.feeds_file):
        feed_urls = get_feed_urls()
    feed_urls = list(dict.fromkeys(feed_urls or []))
    log(f"loaded {len(feed_urls)} feed URLs")
    stories = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as executor:
        for batch in executor.map(fetch_feed, feed_urls):
            stories.extend(batch)
    stories.extend(fetch_afad())  # 2026-12-20 kullanici: deprem haberleri (AFAD)
    unique = {canonical_url(story.link): story for story in stories}
    now = dt.datetime.now(dt.timezone.utc)
    stories = []
    political = 0
    foreign = 0
    for story in unique.values():
        if not story.published:
            continue
        # User's rule of 2026-12-08: political news may be posted too (the old ban is off by default)
        if BLOCK_DOMESTIC_POLITICS and is_domestic_politics(story):
            political += 1
            continue
        if not is_turkish(story):
            foreign += 1
            continue
        age_minutes = max(0, (now - story.published).total_seconds() / 60)
        max_age_minutes = story_age_limit_minutes(story)
        if age_minutes <= max_age_minutes:
            stories.append(story)
    log(f"parsed {len(stories)} eligible stories within priority windows; skipped {foreign} non-Turkish stories"
        + (f" and {political} domestic political stories" if BLOCK_DOMESTIC_POLITICS else "; political news allowed"))
    if args.dry_run:
        for story in sorted(stories, key=lambda item: (story_priority(item), item.score, item.published), reverse=True)[:20]:
            print(json.dumps({"priority": story_priority(story), "score": story.score, "video": bool(story.video_url), "source": story.source, "title": story.title, "url": story.link, "published": story.published.isoformat()}, ensure_ascii=True))
        return 0
    state_path = os.getenv("POSTED_URLS_FILE", "/state/posted-urls.json")
    try:
        posted, posted_headlines, last_posted, recent_titles = previously_posted(session, h)
    except Exception as exc:
        log(f"could not sync with current WhatsApp Status history; skipping this poll to avoid duplicate posts ({type(exc).__name__})")
        return 0
    sync_posted_urls(state_path, posted)
    # WhatsApp may not list a Status posted minutes ago yet; this bot's own record of it counts too,
    # so the 30-minute gap between instant posts holds (08:30 and 08:45 posts on 2026-12-08)
    own_last = last_post_from_state(state_path)
    if own_last and (last_posted is None or own_last > last_posted):
        last_posted = own_last
    if not my_turn(last_posted):
        return 0
    try:
        post_special_day(session, h)
    except Exception as exc:
        log(f"special-day greeting failed; trying again next poll ({type(exc).__name__}: {exc})")
    if another_bot_just_posted(last_posted):
        return 0
    posted |= load_posted_urls(state_path)
    posted_headlines |= load_story_fingerprints(state_path)
    # Also the titles posted in the last 24 hours whose Status was deleted on the phone since
    recent_titles += [title for title in load_recent_titles(state_path, hours=48) if title not in recent_titles]  # 2026-12-21: 30 gun -> 48 saat; gevsek 'ayni olay' kontrolu 30 gunde videolu Instagram haberlerinin cogunu eliyordu (24 saatte 173). Ayni haber tekrar paylasilmaz kurali URL + baslik parmak izi (0.65) ile 10 yil korunur
    if not stories:
        log("no eligible news")
        return 0
    choices = [story for story in stories if canonical_url(story.link) not in posted]
    novel = []
    for story in choices:
        fingerprint = story_fingerprint(story)
        # 2026-12-21 kullanici: Van'da yeni 5.4 deprem, dunku 5.7 "ayni haber" sanildi. Yeni (daha once
        # kaydedilmemis) buyuk deprem benzer basliga ragmen elenmez; ayni deprem quake_already_posted ile ayiklanir.
        if is_big_quake(story) and not quake_already_posted(state_path, story):
            novel.append(story)
            continue
        # Baska ildeki yeni cokme, eski bir cokme haberinin basligina benzedigi icin elenmesin
        if is_collapse_news(story) and not collapse_already_posted(state_path, story, recent_titles):
            novel.append(story)
            continue
        if any(headline_similarity(fingerprint, old) >= 0.65 for old in posted_headlines):
            log(f"suppressing same-news alternate link: source={story.source}; media={'video' if story.video_url else 'image' if story.image_url else 'text'}")
            continue
        # The same event worded differently by another outlet, posted in the last 24 hours
        # by either bot (PC Docker or GitHub) on this WhatsApp account
        if any(same_event(story.title, title) or same_crime_event(story.title, title) for title in recent_titles):
            log(f"suppressing same event from another outlet: source={story.source}")
            continue
        novel.append(story)
    if not novel:
        log("all eligible stories match a posted URL or same-news headline; suppressing duplicates")
        return 0
    # User (2026-12-10): martyr news goes out at once; no timer applies to it
    # User (2026-12-13): explosion news too
    # User (2026-12-14): martyr and explosion priority removed (too many posts); they wait in the normal queue again
    martyrs = [story for story in novel if is_martyr_news(story)] if os.getenv("MARTYR_IMMEDIATE", "true").lower() == "true" else []
    # User (2026-12-23): ALL "at once" posts share one timer: after any of them (martyr, explosion, school or armed attack,
    # earthquake, collapse, funny, India, viral ...) the next one of any kind waits 3h15m. Same timer everywhere: last_instant_post
    os.environ.setdefault("MARTYR_MIN_INTERVAL_MINUTES", "195")
    if martyrs and too_soon(last_instant_post(state_path), "MARTYR_MIN_INTERVAL_MINUTES"):
        log(f"{len(martyrs)} martyr stories wait: last at-once post under 3h15m ago")
        martyrs = []
    martyrs = checked(martyrs, "sehit")
    # User (2026-12-23): school attacks go out at once (shared 3h15m timer)
    if os.getenv("SCHOOL_ATTACK_IMMEDIATE", "true").lower() == "true":
        okul = [story for story in novel if story not in martyrs and is_school_attack_now(story)]
        os.environ.setdefault("SCHOOL_MIN_INTERVAL_MINUTES", "195")
        if okul and too_soon(last_instant_post(state_path), "SCHOOL_MIN_INTERVAL_MINUTES"):
            log(f"{len(okul)} school attack stories wait: last at-once post under 3h15m ago")
            okul = []
        martyrs += checked(okul, "okul")
    # User (2026-12-23): every explosion goes out at once again (shared 3h15m timer)
    if os.getenv("BLAST_IMMEDIATE", "true").lower() == "true":
        patlama = [story for story in novel if story not in martyrs and is_explosion_now(story)]
        os.environ.setdefault("BLAST_MIN_INTERVAL_MINUTES", "195")
        if patlama and too_soon(last_instant_post(state_path), "BLAST_MIN_INTERVAL_MINUTES"):
            log(f"{len(patlama)} explosion stories wait: last at-once post under 3h15m ago")
            patlama = []
        martyrs += checked(patlama, "patlama")
    if os.getenv("EXPLOSION_IMMEDIATE", "false").lower() == "true":
        martyrs += [story for story in novel if story not in martyrs and is_explosion_news(story)]
    if os.getenv("ATTACK_IMMEDIATE", "false").lower() == "true":  # user 2026-12-13: attacks, school attacks first
        martyrs += [story for story in novel if story not in martyrs and is_attack_news(story)]
    if martyrs:
        martyrs.sort(key=lambda item: (is_martyr_news(item), is_school_attack(item), bool(item.video_url),
                                       bool(item.image_url), item.score), reverse=True)
        try:
            recipients = excluded_recipients(session, h)
        except Exception as exc:
            log(f"could not build the recipient list; skipping martyr news this poll ({type(exc).__name__})")
            recipients = []
        if recipients is None or recipients:
            for chosen in martyrs[:3]:
                if not (chosen.video_url or chosen.image_url):
                    chosen.image_url = page_image(chosen.link)
                if not still_unposted(chosen, session, h) or not claim_story(chosen):
                    continue
                original = chosen.title
                martyr = is_martyr_news(chosen)
                if martyr:
                    chosen.title = f"{MARTYR_LINE}\n\n{original}"
                done = post_story(chosen, session, h, recipients, allow_text=True, allow_card=True)
                chosen.title = original
                if done:
                    log(f"posted {'martyr' if martyr else 'school attack' if is_school_attack(chosen) else 'attack' if is_attack_news(chosen) else 'explosion'} news at once; source={chosen.source}")
                    save_posted_url(state_path, chosen.link)
                    save_story_record(state_path, chosen, True)
                    return 0
        novel = [story for story in novel if story not in martyrs]
    # 2026-12-20 kullanici: "5 ustu depremleri hemen paylas" - tum sayaclari ve aralik kurallarini atlar.
    # Ayni deprem (ayni buyukluk ve yer, 7 gun icinde) AFAD'dan ve haber sitesinden iki kez paylasilmaz.
    # 2026-12-21 kullanici: hemen paylasilanlar (deprem, komik/hayvan, silahli saldiri videosu, Hindistan, viral)
    # kendi aralarinda en az 3 saat 15 dk; 3s15dk genel beklemeye takilmaz
    os.environ.setdefault("DEPREM_MIN_INTERVAL_MINUTES", "195")
    # 2026-12-22 kullanici: coken binalar da hemen; 2026-12-23: butun ani paylasimlarla ortak 3 saat 15 dk sayaci
    depremler = [story for story in novel if is_big_quake(story) and not quake_already_posted(state_path, story)]
    if os.getenv("COLLAPSE_IMMEDIATE", "true").lower() == "true":
        depremler += [story for story in novel if story not in depremler and is_collapse_news(story)
                      and not collapse_already_posted(state_path, story, recent_titles)]
    if depremler and too_soon(last_instant_post(state_path), "DEPREM_MIN_INTERVAL_MINUTES"):
        log(f"{len(depremler)} earthquake/collapse stories wait: last at-once post under 3h15m ago")
        depremler = []
    depremler = [story for story in depremler if is_big_quake(story) or checked([story], "cokme")]
    if depremler:
        depremler.sort(key=lambda item: (is_big_quake(item), bool(item.video_url), bool(item.image_url), quake_magnitude(item),
                                         item.published), reverse=True)
        try:
            recipients = excluded_recipients(session, h)
        except Exception as exc:
            log(f"could not build the recipient list; skipping earthquake news this poll ({type(exc).__name__})")
            recipients = []
        if recipients is None or recipients:
            for chosen in depremler[:3]:
                if not (chosen.video_url or chosen.image_url) and chosen.source != AFAD_SOURCE:
                    chosen.image_url = page_image(chosen.link)
                if not still_unposted(chosen, session, h) or not claim_story(chosen):
                    continue
                if post_story(chosen, session, h, recipients, allow_text=True, allow_card=True):
                    quake = is_big_quake(chosen)
                    log(f"posted {f'M{quake_magnitude(chosen):.1f} earthquake' if quake else 'building collapse'} at once; source={chosen.source}")
                    save_posted_url(state_path, chosen.link)
                    save_story_record(state_path, chosen, True)
                    if quake:
                        save_quake(state_path, chosen)
                    return 0
        novel = [story for story in novel if story not in depremler]
    # User (2026-12-24): armed attacks in Adana at once, with or without a video
    if os.getenv("ADANA_SHOOTING_IMMEDIATE", "true").lower() == "true":
        adana = [story for story in novel if is_adana_shooting(story) or is_workplace_shooting(story)]
        os.environ.setdefault("ADANA_MIN_INTERVAL_MINUTES", "195")
        if adana and too_soon(last_instant_post(state_path), "ADANA_MIN_INTERVAL_MINUTES"):
            log(f"{len(adana)} Adana/workplace shooting stories wait: last at-once post under 3h15m ago")
            adana = []
        adana.sort(key=lambda item: (bool(item.video_url), bool(item.image_url), item.published), reverse=True)
        # only when the checker says yes; otherwise the story stays in the normal queue
        adana = [story for story in adana[:4] if checker_says(story, "adana" if is_adana_shooting(story) else "isyeri") == "evet" and checker_says(story, "genel") != "evet"]
        if adana:
            try:
                recipients = excluded_recipients(session, h)
            except Exception as exc:
                log(f"could not build the recipient list; skipping Adana news this poll ({type(exc).__name__})")
                recipients = []
            if recipients is None or recipients:
                for chosen in adana:
                    if not (chosen.video_url or chosen.image_url):
                        chosen.image_url = page_image(chosen.link)
                    if not still_unposted(chosen, session, h) or not claim_story(chosen):
                        continue
                    if post_story(chosen, session, h, recipients, allow_text=True, allow_card=True):
                        log(f"posted Adana/workplace shooting news at once; source={chosen.source}")
                        save_posted_url(state_path, chosen.link)
                        save_story_record(state_path, chosen, True)
                        return 0
    # User (2026-12-23): GTA 6 at once; martyr, attack, explosion, earthquake and collapse news above come first
    if os.getenv("GTA6_IMMEDIATE", "true").lower() == "true":
        # User (2026-12-24): "GTA 6 nin her haberini paylasma, sadece garip olanlarini paylas"; plain GTA 6 posts from
        # the social pages never go out, not from the ordinary queue either
        gta_hepsi = [story for story in novel if is_gta6_story(story)]
        novel = [story for story in novel if story not in gta_hepsi]
        gta = [story for story in gta_hepsi if story.video_url or story.image_url]
        os.environ.setdefault("GTA6_MIN_INTERVAL_MINUTES", "195")
        if gta and too_soon(last_instant_post(state_path), "GTA6_MIN_INTERVAL_MINUTES"):
            log(f"{len(gta)} GTA 6 stories wait: last at-once post under 3h15m ago")
            gta = []
        gta.sort(key=lambda item: (bool(item.video_url), item.published), reverse=True)
        # strange = "evet"; when the checker cannot decide the post is left out
        gta = [story for story in gta[:6] if checker_says(story, "gta") == "evet"][:3]
        gta = [story for story in gta if checker_says(story, "genel") != "evet"]  # "evet" = misleading
        if gta:
            try:
                recipients = excluded_recipients(session, h)
            except Exception as exc:
                log(f"could not build the recipient list; skipping GTA 6 news this poll ({type(exc).__name__})")
                recipients = []
            if recipients is None or recipients:
                for chosen in gta[:3]:
                    if not still_unposted(chosen, session, h) or not claim_story(chosen):
                        continue
                    if post_story(chosen, session, h, recipients, allow_text=True, allow_card=True):
                        log(f"posted GTA 6 news at once; source={chosen.source}")
                        save_posted_url(state_path, chosen.link)
                        save_story_record(state_path, chosen, True)
                        return 0
    # Rule book (GOREV-Haber-Merkezi.md) is the bot's main task:
    # - video stories always first; then breaking RSS, then other RSS
    # - funny/viral/reaction stories and very important breaking news go out at once (score >= INSTANT_MIN_SCORE),
    #   at least 30 minutes apart, without resetting the 4h15m timer
    # - everything else goes out every 4h15m (score >= NORMAL_MIN_SCORE)
    scores: dict[int, int] = {}

    def score_of(item: Story) -> int:
        if id(item) not in scores:
            scores[id(item)] = importance_score(item, novel)
        return scores[id(item)]

    novel.sort(key=lambda item: (queue_rank(item), story_priority(item), item.score, item.published), reverse=True)
    _onceki = len(novel)
    novel = [story for story in novel if not deprem_takip_haberi(state_path, story)]   # 2026-12-20 ayni deprem tekrar
    if len(novel) != _onceki:
        log(f"{_onceki - len(novel)} follow-up earthquake stories skipped (an earthquake was posted in the last 24h)")
    # User's rule (2026-12-08, evening): three separate timers, each counted from this bot's last
    # post of the same kind: X videos 4h15m, breaking RSS 5h15m, other RSS 6h15m.
    # Any two posts stay ANY_POST_MIN_GAP_MINUTES apart; other RSS also keeps
    # NORMAL_AFTER_ANY_POST_MINUTES (2h15m) after any post.
    funny_now = []
    if FUNNY_IMMEDIATE and not too_soon(last_instant_post(state_path), "FUNNY_MIN_INTERVAL_MINUTES"):
        funny_now = [story for story in novel if is_funny_story(story) and score_of(story) >= FUNNY_MIN_SCORE]
        # 2026-12-21: komik/hayvanli olanlarda once videolular
        funny_now.sort(key=lambda item: (bool(item.video_url), oncelik_sirasi(item), score_of(item), item.score), reverse=True)
    # 2026-12-19 kullanici: "silahli saldiri haberlerini hemen paylas, bu tarz olanlari" (23 Derece: Ankara pastane
    # saldirisi videosu). Silahli saldiri/vurulma haberleri tum sayaclari atlar; iki saldiri paylasimi arasi en az
    # ATTACK_MIN_INTERVAL_MINUTES (2026-12-21: 2 saat 15 dk); diger sayaclari sifirlamaz (anlik kayit).
    saldiri_now = []
    if not funny_now and not too_soon(last_instant_post(state_path), "ATTACK_MIN_INTERVAL_MINUTES"):
        # 2026-12-20 kullanici: "silahli vurma VIDEOSU varsa aniden paylas; videosuz silahli haberler normal saatinde"
        saldiri_now = [story for story in novel if is_attack_story(story) and story.video_url]
        saldiri_now.sort(key=lambda item: (bool(item.video_url), bool(item.image_url), score_of(item), item.score), reverse=True)
        funny_now = saldiri_now
    # 2026-12-21 kullanici: X'teki Hindistan haberleri tum sayaclari atlar; son anlik paylasimdan en az
    # INDIA_MIN_INTERVAL_MINUTES (kullanici: 2 saat 15 dk) sonra
    hindistan_now = []
    if not funny_now and not too_soon(last_instant_post(state_path), "INDIA_MIN_INTERVAL_MINUTES"):
        hindistan_now = [story for story in novel if is_india_x_story(story)]
        hindistan_now.sort(key=lambda item: (bool(item.video_url), bool(item.image_url), score_of(item), item.score), reverse=True)
        funny_now = hindistan_now
    gap_blocked = too_soon(last_posted, "ANY_POST_MIN_GAP_MINUTES")
    # Instant posts (user, 2026-12-08 night): funny/viral/reaction stories and very important breaking
    # news skip the kind timers, need score >= INSTANT_MIN_SCORE, stay PRIORITY_MIN_INTERVAL_MINUTES
    # (3h15m) after the last instant post, and do not reset the kind timers.
    instant = []
    if not funny_now and not too_soon(last_instant_post(state_path), "PRIORITY_MIN_INTERVAL_MINUTES"):
        instant = [story for story in novel
                   if story not in funny_now and (is_instant_social(story) or (EMERGENCY_IMMEDIATE and is_breaking(story)))
                   and score_of(story) >= INSTANT_MIN_SCORE]
        instant.sort(key=lambda item: (oncelik_sirasi(item), score_of(item), item.score), reverse=True)
    if gap_blocked and not funny_now and not instant:
        return 0
    due_kinds = set()
    for kind, env_name in KIND_INTERVAL_ENV.items():
        if gap_blocked:
            break
        if too_soon(last_post_of_kind(state_path, kind), env_name):
            continue
        if kind == "other" and too_soon(last_posted, "NORMAL_AFTER_ANY_POST_MINUTES"):
            continue
        due_kinds.add(kind)
    if not due_kinds and not instant and not funny_now:
        return 0
    by_kind: dict[str, list[Story]] = {kind: [] for kind in KIND_INTERVAL_ENV}
    for story in novel:
        kind = story_kind(story)
        if story not in instant and story not in funny_now and kind in due_kinds and score_of(story) >= NORMAL_MIN_SCORE and not (kind == "other" and normal_story_too_young(story)):
            by_kind[kind].append(story)
    for kind in by_kind:
        by_kind[kind].sort(key=lambda item: (oncelik_sirasi(item), score_of(item), item.score), reverse=True)
    # Kept for the code below: X videos, then breaking RSS, then other RSS (user's order)
    priority = by_kind["x_video"]
    breaking = by_kind["breaking"]
    normal = by_kind["other"]
    if not funny_now and not instant and not priority and not breaking and not normal:
        log(f"due: {', '.join(KIND_LABEL[k] for k in sorted(due_kinds))}; no story reaches the importance score {NORMAL_MIN_SCORE}; waiting for new content")
        return 0
    for label, group in (("funny", funny_now[:3]), ("instant", instant[:3]), ("X video", priority[:3]), ("breaking RSS", breaking[:3]), ("other RSS", normal[:3])):
        for item in group:
            log(f"candidate {label}: score={score_of(item)}/100; video={'yes' if item.video_url else 'no'}; source={item.source}")
    try:
        recipients = excluded_recipients(session, h)
    except Exception as exc:
        # Never fall back to "everyone": blocked numbers must not see the Status
        log(f"could not build the recipient list without blocked numbers; skipping this poll ({type(exc).__name__})")
        return 0
    if recipients is not None and len(recipients) == 0:
        log("no recipients remain after blocklist")
        return 0
    # Breaking news goes out right away; without media it gets a news card.
    # If none of it can be posted, the regular stories still get their turn
    # once the interval (2h15m) is over. Regular stories need media, so the
    # next best few are tried as well.
    batches = []
    if saldiri_now:
        log(f"{len(saldiri_now)} armed-attack stories; posting at once")
        batches.append((saldiri_now[:5], True))
    elif hindistan_now:
        log(f"{len(hindistan_now)} India stories from X; posting at once")
        batches.append((hindistan_now[:5], True))
    elif funny_now:
        log(f"{len(funny_now)} funny/laughing-emoji stories; posting at once")
        batches.append((funny_now[:5], "funny"))
    if instant:
        log(f"{len(instant)} instant stories (funny/viral/reaction or very important); posting without waiting for the timers")
        batches.append((instant[:5], True))
    # X videos, then breaking RSS, then other RSS (user's order); each counts only for its own timer
    if priority:
        log(f"{len(priority)} X video stories due (every {os.getenv('X_VIDEO_INTERVAL_MINUTES')} min)")
        batches.append((priority[:5], False))
    if breaking:
        log(f"{len(breaking)} breaking RSS stories due (every {os.getenv('BREAKING_RSS_INTERVAL_MINUTES')} min)")
        breaking.sort(key=lambda item: (story_priority(item), bool(item.video_url or item.image_url)), reverse=True)
        batches.append((breaking[:5], False))
    if normal:
        batches.append((normal[:5], False))
    text_ok = bool(breaking or instant) and not too_soon(last_posted, "BREAKING_TEXT_MIN_INTERVAL_MINUTES")
    for batch, instant in batches:
        # Stories with their own image or video first; then the best story
        # without media gets a news card (breaking news: a text Status if the
        # card cannot be made)
        # A feed without an image: use the article page's own photo before falling back to a news card
        for story in [item for item in batch if not (item.video_url or item.image_url)][:4]:
            story.image_url = page_image(story.link)
            if story.image_url:
                log(f"image taken from the article page; source={story.source}")
        with_media = [story for story in batch if story.video_url or story.image_url]
        with_media.sort(key=lambda item: bool(item.video_url), reverse=True)  # videos always first
        if with_media:
            # When several outlets cover the same event, post only the one with the best image
            best = best_image_story(with_media[0], novel)
            with_media = [best] + [story for story in with_media if story is not best and not same_event(best.title, story.title)]
        without_media = [story for story in batch if not (story.video_url or story.image_url) and (not is_breaking(story) or text_ok)]
        attempts = [(story, False) for story in with_media] + [(story, True) for story in without_media[:1]]
        for chosen, card in attempts:
            if not still_unposted(chosen, session, h):
                return 0
            if checker_says(chosen, "genel") == "evet":  # misleading, garbled or an advert: never posted
                continue
            if not claim_story(chosen):
                continue
            if post_story(chosen, session, h, recipients, allow_text=card and is_breaking(chosen), allow_card=card):
                save_posted_url(state_path, chosen.link)
                save_story_record(state_path, chosen, instant)
                return 0
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        log(f"run failed: {type(exc).__name__}: {exc}")
        raise SystemExit(1)

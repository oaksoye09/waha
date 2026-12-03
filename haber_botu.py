import os
import time
import feedparser
import requests

# WAHA ile aynı konteynerde çalıştığı için yerel port üzerinden doğrudan bağlanır
WAHA_URL = os.getenv("WAHA_URL", "http://localhost:3000").rstrip("/")
WAHA_API_KEY = os.getenv("WAHA_API_KEY", "")
SESSION = os.getenv("SESSION", "default")

paylasilanlar = set()


def waha_hazir_mi():
  headers = {"X-Api-Key": WAHA_API_KEY} if WAHA_API_KEY else {}
  try:
    res = requests.get(
        f"{WAHA_URL}/api/sessions/{SESSION}", headers=headers, timeout=5
    )
    if res.status_code == 200:
      return res.json().get("status") == "WORKING"
  except Exception:
    pass
  return False


def duruma_at(baslik, link):
  headers = {"Content-Type": "application/json"}
  if WAHA_API_KEY:
    headers["X-Api-Key"] = WAHA_API_KEY

  payload = {
      "text": f"📰 *{baslik}*\n\n🔗 {link}",
      "backgroundColor": "#1E1E1E",
      "font": 1,
  }
  res = requests.post(
      f"{WAHA_URL}/api/{SESSION}/status/text",
      json=payload,
      headers=headers,
      timeout=30,
  )
  print(f"[Haber Botu] Durum sonucu ({res.status_code}): {baslik}")
  return res.status_code in (200, 201)


def baslat():
  print("[Haber Botu] Başlatıldı, WAHA oturumunun açılması bekleniyor...")
  while not waha_hazir_mi():
    time.sleep(10)

  print("[Haber Botu] WAHA hazır! feeds.txt kontrol ediliyor...")
  ilk_calisma = True

  while True:
    try:
      with open("feeds.txt", "r", encoding="utf-8") as f:
        linkler = [
            l.strip()
            for l in f
            if l.strip() and not l.strip().startswith("#")
        ]

      for feed_url in linkler:
        feed = feedparser.parse(feed_url)
        if not feed.entries:
          continue

        son_haber = feed.entries[0]
        haber_link = son_haber.get("link", "")
        baslik = son_haber.get("title", "Son Dakika")

        if haber_link and haber_link not in paylasilanlar:
          if duruma_at(baslik, haber_link):
            paylasilanlar.add(haber_link)
            if ilk_calisma:
              ilk_calisma = False
              break
    except Exception as e:
      print("[Haber Botu] Hata:", e)

    time.sleep(300)  # 5 dakikada bir kontrol eder


if __name__ == "__main__":
  baslat()

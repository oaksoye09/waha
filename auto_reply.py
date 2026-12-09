#!/usr/bin/env python3
"""Otomatik cevap: sana WhatsApp'tan (ve Oracle'da Telegram'dan) birebir yazanlara sabit bir mesaj gonderir.

Sira (haber botu gibi): PC -> Oracle -> Fly -> Render. Her kopya ayni WhatsApp hesabinin mesajlarini gorur;
gelen bir mesaja once PC cevap verir, kendi sirasi gelene kadar bekleyen digerleri sohbette bir cevap
(veya senin yazdigin bir mesaj) gorunce vazgecer. Render bir sunucu calistiramadigi icin GitHub isinde
--poll ile son sohbetlere bakar.

Acik/kapali ve metin: depodaki auto-reply.json (AR_CONFIG_URL), birkac dakikada bir okunur.
"""
import collections, json, os, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

E = os.environ
ROLE = E.get("AR_ROLE", "pc").lower()
WAHA_URL = E.get("WAHA_URL", "http://127.0.0.1:3000").rstrip("/")
WAHA_KEY = E.get("WAHA_API_KEY") or E.get("WAHA_KEY", "")
SESSION = E.get("WAHA_SESSION", "default")
CONFIG_URL = E.get("AR_CONFIG_URL", "https://raw.githubusercontent.com/oaksoye09/waha/core/auto-reply.json")
DEFAULT_TEXT = "Şu an çevrimdışıyım, daha sonra size ulaşacağım."
# Gelen mesajdan sonra bekleme: once PC cevap verir, digerleri ancak o cevap vermezse
DELAY = {"pc": 20, "oracle": 45, "hermes": 58, "fly": 70, "render": 95}.get(ROLE, 45)
# "hermes": cevap Oracle'daki Hermes'in kendi WhatsApp baglantisindan gider (hermes send)
SENDER = E.get("AR_SENDER", "hermes" if ROLE == "hermes" else "waha")
PORT = int(E.get("AR_PORT", "8090"))
DATA = E.get("AR_DATA", "/data")
PRIVATE = ("@c.us", "@s.whatsapp.net", "@lid")

CFG = {"enabled": E.get("AR_ENABLED_DEFAULT", "true") == "true", "text": DEFAULT_TEXT, "cooldown_hours": 12}
STATE = {"fetched": 0.0}


def log(msg):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), f"[otomatik-cevap {ROLE}]", msg, flush=True)


def refresh_config(force=False):
    if not force and time.time() - STATE["fetched"] < 180:
        return
    STATE["fetched"] = time.time()
    try:
        with urllib.request.urlopen(CONFIG_URL + "?t=" + str(int(time.time() // 60)), timeout=15) as r:
            data = json.load(r)
        for k in ("enabled", "text", "cooldown_hours"):
            if k in data:
                CFG[k] = data[k]
    except Exception as e:
        log(f"ayar dosyasi okunamadi, son ayarla devam: {str(e)[:80]}")
    # Sunucudaki yerel anahtar (otomatik-cevap kapat) her seyin onunde gelir
    if os.path.exists(os.path.join(DATA, "disabled")):
        CFG["enabled"] = False


def cooldown():
    return float(CFG.get("cooldown_hours") or 12) * 3600


def waha(path, payload=None, method=None):
    req = urllib.request.Request(WAHA_URL + path, json.dumps(payload).encode() if payload is not None else None,
                                 {"Content-Type": "application/json", "X-Api-Key": WAHA_KEY}, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def is_private(chat):
    return bool(chat) and chat.endswith(PRIVATE) and not chat.startswith("status@")


def send_wa(chat):
    text = CFG.get("text") or DEFAULT_TEXT
    if SENDER == "hermes":
        import subprocess
        jid = chat.replace("@c.us", "@s.whatsapp.net")
        subprocess.run([E.get("HERMES_BIN", os.path.expanduser("~/.local/bin/hermes")), "send", "-q", "-t", "whatsapp:" + jid, text],
                       check=True, timeout=60, capture_output=True)
        return
    waha("/api/sendText", {"session": SESSION, "chatId": chat, "text": text})


# ---------------- Sohbet durumu (WhatsApp ve Telegram) ----------------
class Chats:
    def __init__(self):
        self.lock = threading.Lock()
        self.quiet_until = {}     # sohbet -> bu zamana kadar otomatik cevap yok
        self.timers = {}

    def answered(self, key):
        """Sohbete bizden bir mesaj gitti (sen, ya da baska bir kopyanin cevabi)."""
        with self.lock:
            self.quiet_until[key] = time.time() + cooldown()
            t = self.timers.pop(key, None)
        if t:
            t.cancel()

    def incoming(self, key, send, delay):
        refresh_config()
        with self.lock:
            if not CFG.get("enabled") or time.time() < self.quiet_until.get(key, 0) or key in self.timers:
                return
            t = threading.Timer(delay, self._fire, (key, send))
            t.daemon = True
            self.timers[key] = t
            t.start()

    def _fire(self, key, send):
        with self.lock:
            if self.timers.pop(key, None) is None:
                return
            if not CFG.get("enabled") or time.time() < self.quiet_until.get(key, 0):
                return
            self.quiet_until[key] = time.time() + cooldown()
        try:
            if send() is not False:
                log(f"cevap gonderildi ({key[:2]})")
        except Exception as e:
            log(f"gonderilemedi: {str(e)[:100]}")


chats = Chats()
ME = {"id": ""}


LID_CACHE = {}


def _user(jid):
    return str(jid or "").split("@")[0].split(":")[0]


def lid_to_phone(lid):
    """@lid kimligini telefon numarasina cevirir (WAHA'nin lids listesi); bulamazsa None."""
    if lid in LID_CACHE:
        return LID_CACHE[lid]
    phone = None
    try:
        r = waha(f"/api/{SESSION}/lids/{urllib.request.quote(lid)}") or {}
        pn = r.get("pn") or r.get("phone") or ""
        phone = _user(pn) or None
    except Exception:
        pass
    LID_CACHE[lid] = phone
    return phone


def chat_key(p, from_me):
    """Ayni kisi gelen mesajda @lid, giden mesajda telefon numarasiyla gelebilir; ikisini ayni anahtara indirger."""
    info = (p.get("_data") or {}).get("Info") or {}
    cands = [info.get("RecipientAlt") if from_me else info.get("SenderAlt"), info.get("Chat"),
             p.get("to") if from_me else p.get("from")]
    cands = [c for c in cands if isinstance(c, str) and c]
    for c in cands:
        if c.endswith(("@s.whatsapp.net", "@c.us")):
            return _user(c)
    for c in cands:
        if c.endswith("@lid"):
            return lid_to_phone(c) or "lid:" + _user(c)
    return None


def wa_event(ev):
    if ev.get("event") not in ("message", "message.any"):
        return
    p = ev.get("payload") or {}
    from_me = bool(p.get("fromMe"))
    info = (p.get("_data") or {}).get("Info") or {}
    chat_jid = info.get("Chat") or (p.get("to") if from_me else p.get("from")) or ""
    if not is_private(chat_jid) or info.get("IsGroup"):
        return
    key = chat_key(p, from_me)
    if not key:
        return
    if ME["id"] and key == ME["id"]:
        return  # kendi kendine sohbet (Hermes)
    if time.time() - float(p.get("timestamp") or time.time()) > 300:
        return  # yeniden baglanirken gelen eski mesajlar
    if from_me:
        chats.answered("wa:" + key)
    else:
        reply_to = p.get("from")

        def send():
            # Program yeniden baslamis olsa bile: sen (ya da baska bir kopya) son 12 saatte bu sohbete
            # yazdiysan cevap gitmez. Sohbet gecmisine WhatsApp'tan bakilir.
            if owner_wrote_recently(reply_to):
                log("sohbete son 12 saatte yazilmis; cevap gonderilmedi")
                return False
            send_wa(reply_to)
        chats.incoming("wa:" + key, send, DELAY)


def owner_wrote_recently(chat):
    try:
        msgs = waha(f"/api/{SESSION}/chats/{urllib.request.quote(chat)}/messages?limit=30&downloadMedia=false") or []
    except Exception:
        return False
    now = time.time()
    return any(m.get("fromMe") and now - float(m.get("timestamp") or 0) < cooldown() for m in msgs)


class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        try:
            wa_event(json.loads(raw))
        except Exception as e:
            log(f"webhook hatasi: {str(e)[:100]}")

    def do_GET(self):
        refresh_config()
        self.send_response(200); self.end_headers()
        self.wfile.write(("acik" if CFG.get("enabled") else "kapali").encode())

    def log_message(self, *a):
        pass


def ensure_webhook():
    """Bu WAHA oturumunun gelen mesajlari bu programa gondermesini saglar (bir kez ayarlanir)."""
    url = E.get("AR_WEBHOOK_URL")
    if not url:
        return
    for _ in range(60):
        try:
            s = waha(f"/api/sessions/{SESSION}")
            me = waha(f"/api/sessions/{SESSION}/me") or {}
            ME["id"] = str(me.get("id", "")).split("@")[0].split(":")[0]
            cfg = s.get("config") or {}
            current = cfg.get("webhooks") or []
            if any(h.get("url") == url and "message.any" in (h.get("events") or []) for h in current):
                log("WhatsApp baglantisi hazir"); return
            # Ayni oturuma bagli diger kopyalarin adresleri korunur (Oracle'da hem servis hem Hermes sirasi var)
            cfg["webhooks"] = [h for h in current if h.get("url") != url] + [{"url": url, "events": ["message.any"]}]
            waha(f"/api/sessions/{SESSION}", {"config": cfg}, method="PUT")
            log("WhatsApp mesajlari bu programa yonlendirildi"); return
        except Exception as e:
            log(f"WAHA bekleniyor: {str(e)[:80]}")
        time.sleep(15)


# ---------------- Render: GitHub isinde son sohbetlere bak ----------------
def poll_once():
    refresh_config(force=True)
    if not CFG.get("enabled"):
        log("kapali"); return
    now = time.time()
    me = waha(f"/api/sessions/{SESSION}/me") or {}
    me_id = str(me.get("id", "")).split("@")[0].split(":")[0]
    sent = 0
    for c in waha(f"/api/{SESSION}/chats/overview?limit=30") or []:
        chat, lm = c.get("id", ""), c.get("lastMessage") or {}
        if not is_private(chat) or chat.split("@")[0] == me_id or lm.get("fromMe"):
            continue
        age = now - float(lm.get("timestamp") or 0)
        if not (DELAY <= age <= 20 * 60):
            continue
        msgs = waha(f"/api/{SESSION}/chats/{chat}/messages?limit=30&downloadMedia=false") or []
        if any(m.get("fromMe") and now - float(m.get("timestamp") or 0) < cooldown() for m in msgs):
            continue  # son 12 saatte bu sohbete zaten cevap gitti (ya da sen yazdin)
        try:
            send_wa(chat); sent += 1
        except Exception as e:
            log(f"gonderilemedi: {str(e)[:100]}")
    log(f"{sent} sohbete cevap gonderildi")


# ---------------- Telegram (kisisel hesap, sadece oturum dosyasi olan kopyada) ----------------
def telegram_loop():
    sess = os.path.join(DATA, "tg.session")
    if not os.path.exists(sess):
        return
    import asyncio
    from telethon import TelegramClient, events
    from telethon.sessions import StringSession
    cfg = json.load(open(os.path.join(DATA, "tg.json")))

    async def run():
        client = TelegramClient(StringSession(open(sess).read().strip()), int(cfg["api_id"]), cfg["api_hash"])
        loop = asyncio.get_running_loop()

        @client.on(events.NewMessage(incoming=True))
        async def on_in(ev):
            if not ev.is_private or ev.sender_id in (777000, 42777):
                return
            s = await ev.get_sender()
            if s is None or getattr(s, "bot", False) or getattr(s, "is_self", False) or getattr(s, "support", False):
                return
            chat = ev.chat_id
            send = lambda: asyncio.run_coroutine_threadsafe(client.send_message(chat, CFG.get("text") or DEFAULT_TEXT), loop).result(60)
            chats.incoming(f"tg:{chat}", send, 20)

        @client.on(events.NewMessage(outgoing=True))
        async def on_out(ev):
            if ev.is_private and (ev.raw_text or "") != (CFG.get("text") or DEFAULT_TEXT):
                chats.answered(f"tg:{ev.chat_id}")

        await client.connect()
        if not await client.is_user_authorized():
            log("Telegram oturumu gecersiz"); return
        log("Telegram hazir")
        await client.run_until_disconnected()

    while True:
        try:
            asyncio.run(run())
        except Exception as e:
            log(f"Telegram hatasi: {str(e)[:120]}")
        time.sleep(120)


def main():
    if "--poll" in sys.argv:
        poll_once(); return
    os.makedirs(DATA, exist_ok=True)
    refresh_config(force=True)
    log(f"calisiyor ({'acik' if CFG['enabled'] else 'kapali'}, bekleme {DELAY} sn)")
    threading.Thread(target=ensure_webhook, daemon=True).start()
    threading.Thread(target=telegram_loop, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", PORT), Hook).serve_forever()


if __name__ == "__main__":
    main()

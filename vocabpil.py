"""
Vocabpil - Automated German-English vocabulary trainer for Mobile App (PWA) & GitHub Actions.

Mon-Sat (morning, afternoon, night):
    Generates 3 new words per CEFR level (A1, A2, B1, B2) = 12 new words per slot, 36/day.

Sunday:
    - sunday_revision : Weekly summary of the past 6 days' words grouped by level.
    - sunday_story    : One short German story + English translation + 3-question quiz per level.

All vocabulary, stories, and quizzes are saved to data/ (and mirrored to docs/data/ for the PWA),
so words never repeat. When APP_URL / NTFY_TOPIC / Telegram are configured, mobile notifications
redirect straight into the Vocabpil mobile app.

Usage:
    python vocabpil.py morning | afternoon | night | sunday_revision | sunday_story | sync
    Add --force to run any slot regardless of the day of week.
"""
import datetime as dt
import html
import json
import os
import random
import sys
import time
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import requests

BASE = Path(__file__).parent
DATA_DIR = BASE / "data"
DATA_FILE = DATA_DIR / "words.json"
STORIES_FILE = DATA_DIR / "stories.json"
META_FILE = DATA_DIR / "meta.json"
DOCS_DATA_DIR = BASE / "docs" / "data"


def load_env():
    """Read the .env file (used when running locally or from server.py)."""
    p = BASE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


load_env()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.getenv("CHAT_ID", "").strip()
TELEGRAM_MODE = os.getenv("TELEGRAM_MODE", "auto").strip().lower()  # auto | link | full | off
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-2.5-flash-lite"
NTFY_TOPIC = os.getenv("NTFY_TOPIC", "").strip()
NTFY_SERVER = (os.getenv("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
APP_URL = os.getenv("APP_URL", "").strip()
TZ = ZoneInfo(os.getenv("TIMEZONE") or "Asia/Kolkata")

# ===== SETTINGS YOU CAN CHANGE =====
LEVELS = ["A1", "A2", "B1", "B2"]   # remove a level here if you do not want it
WORDS_PER_LEVEL = 3                 # new words per level in every message
# ===================================

SLOTS = ["morning", "afternoon", "night"]
WORDS_PER_SLOT = WORDS_PER_LEVEL * len(LEVELS)

LEVEL_NAME = {"A1": "Beginner", "A2": "Elementary", "B1": "Intermediate", "B2": "Upper-intermediate"}
LEVEL_ICON = {"A1": "🟢", "A2": "🔵", "B1": "🟠", "B2": "🔴"}
LEVEL_HELP = {
    "A1": "absolute beginner: very common everyday words (greetings, family, food, numbers, simple verbs)",
    "A2": "elementary: daily life words (shopping, travel, work, health, past events)",
    "B1": "intermediate: opinions, plans, experiences, news, common idioms and connectors",
    "B2": "upper-intermediate: abstract topics, work and society, nuanced and formal vocabulary",
}
TOPICS = [
    "food and drink", "family and friends", "home and furniture", "travel and transport",
    "work and jobs", "health and body", "shopping and money", "weather and nature",
    "hobbies and free time", "city and directions", "school and learning", "feelings and personality",
    "technology and media", "clothes", "time and daily routine", "culture and society",
]


# ---------- JSON data persistence (synced to data/ and docs/data/) ----------
def _write_json_both(filename, payload):
    encoded = json.dumps(payload, ensure_ascii=False, indent=1)
    for folder in (DATA_DIR, DOCS_DATA_DIR):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / filename).write_text(encoded, encoding="utf-8")


def load_data():
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {"days": {}}


def save_data(data):
    _write_json_both("words.json", data)


def load_stories():
    if STORIES_FILE.exists():
        loaded = json.loads(STORIES_FILE.read_text(encoding="utf-8"))
        loaded.setdefault("stories", {})
        loaded.setdefault("revisions", {})
        return loaded
    return {"stories": {}, "revisions": {}}


def save_stories(stories):
    _write_json_both("stories.json", stories)


def update_meta(data, stories=None, latest_date=None, latest_slot=None, latest_action=None):
    stories = stories or load_stories()
    days = sorted(data.get("days", {}).keys())
    total_words = sum(len(ws) for ws in data.get("days", {}).values())
    prev = {}
    if META_FILE.exists():
        try:
            prev = json.loads(META_FILE.read_text(encoding="utf-8"))
        except Exception:
            prev = {}

    if not latest_date and days:
        latest_date = days[-1]
    if not latest_slot and latest_date and data.get("days", {}).get(latest_date):
        latest_slot = data["days"][latest_date][-1].get("slot", "morning")

    meta = {
        "last_updated": dt.datetime.now(TZ).isoformat(timespec="seconds"),
        "latest_date": latest_date or prev.get("latest_date", ""),
        "latest_slot": latest_slot or prev.get("latest_slot", "morning"),
        "latest_action": latest_action or prev.get("latest_action", "sync"),
        "total_words": total_words,
        "total_days": len(days),
        "total_stories": len(stories.get("stories", {})),
        "app_url": APP_URL,
        "ntfy_enabled": bool(NTFY_TOPIC),
    }
    _write_json_both("meta.json", meta)
    return meta


def sync_docs_data():
    """Ensure docs/data/ matches data/ even after manual edits."""
    data = load_data()
    stories = load_stories()
    save_data(data)
    save_stories(stories)
    return update_meta(data, stories, latest_action="sync")


def known_german(data):
    return {w["de"].strip().lower() for ws in data["days"].values() for w in ws}


# ---------- Gemini AI ----------
def ask_gemini(prompt):
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is missing")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    body = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0},
    }
    last_error = None
    for attempt in range(3):
        try:
            r = requests.post(url, json=body, headers={"x-goog-api-key": GEMINI_API_KEY}, timeout=90)
            if r.status_code != 200:
                raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:300]}")
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            text = text.strip().replace("```json", "").replace("```", "").strip()
            return json.loads(text)
        except Exception as e:
            last_error = e
            print(f"Attempt {attempt + 1} failed: {e}")
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Gemini failed 3 times: {last_error}")


def generate_slot_words(data, topic):
    """One AI request that returns new words for ALL configured CEFR levels."""
    known = known_german(data)
    recent = sorted(known)[-300:]
    taken = set()
    fresh = {lv: [] for lv in LEVELS}
    for _ in range(3):
        need = {lv: WORDS_PER_LEVEL - len(fresh[lv]) for lv in LEVELS if len(fresh[lv]) < WORDS_PER_LEVEL}
        if not need:
            break
        spec = "\n".join(f"- {lv}: {n + 2} words ({LEVEL_HELP[lv]})" for lv, n in need.items())
        result = ask_gemini(
            "You are a German teacher. Give NEW, useful German vocabulary words for these CEFR levels:\n"
            f"{spec}\n"
            f"Preferred topic: {topic} (use other everyday topics if the level has too few words on it). "
            "Mix nouns (always with article der/die/das), verbs and adjectives. "
            "Every word must truly match its own level, not easier and not harder. "
            f"Do NOT use any of these words: {recent + sorted(taken)}. "
            'Return a JSON object with the level as the key, like: {"A1":[{"de":"der Tisch","en":"table",'
            '"example":"Der Tisch ist groß.","example_en":"The table is big."}],"A2":[ ... ]}'
        )
        if isinstance(result, list):
            grouped = {}
            for w in result:
                grouped.setdefault(str(w.get("level", "")).upper(), []).append(w)
            result = grouped
        for lv in need:
            for w in result.get(lv, []):
                if not all(k in w for k in ("de", "en", "example")):
                    continue
                key = w["de"].strip().lower()
                if key in known or key in taken or len(fresh[lv]) >= WORDS_PER_LEVEL:
                    continue
                taken.add(key)
                w.setdefault("example_en", "")
                w["level"] = lv
                fresh[lv].append(w)
    missing = [lv for lv in LEVELS if len(fresh[lv]) < WORDS_PER_LEVEL]
    if missing:
        raise RuntimeError(f"Could not get enough new words for: {missing}")
    return [w for lv in LEVELS for w in fresh[lv]]


def slot_words(slot, today, data):
    """The 12 words of one slot. Created once; if the slot runs again, the same words are reused."""
    day = data["days"].setdefault(today.isoformat(), [])
    existing = [w for w in day if w.get("slot") == slot]
    if len(existing) >= WORDS_PER_SLOT:
        return existing, False
    topic = random.choice(TOPICS)
    new = generate_slot_words(data, topic)
    for w in new:
        w.update(slot=slot, topic=topic)
    day[:] = [w for w in day if w.get("slot") != slot] + new
    save_data(data)
    return new, True


def week_words(today, data):
    """Words from the last 6 days (Monday to Saturday when run on Sunday)."""
    out = []
    for back in range(6, 0, -1):
        d = (today - dt.timedelta(days=back)).isoformat()
        out += data["days"].get(d, [])
    return out


# ---------- App deep link & Push Notifications ----------
def build_app_link(**params):
    if not APP_URL:
        return ""
    clean = {k: v for k, v in params.items() if v}
    if not clean:
        return APP_URL
    sep = "&" if "?" in APP_URL else "?"
    return f"{APP_URL}{sep}{urlencode(clean)}"


def send_ntfy(title, message, click_url="", tags="books,de"):
    """Send a free mobile push notification via ntfy.sh that opens the Vocabpil app on tap."""
    if not NTFY_TOPIC:
        return False
    url = f"{NTFY_SERVER}/{NTFY_TOPIC}"
    headers = {
        "Title": title.encode("utf-8"),
        "Tags": tags,
        "Priority": "default",
    }
    if click_url:
        headers["Click"] = click_url
        headers["Actions"] = f"view, Open Vocabpil App, {click_url}"
    try:
        r = requests.post(url, data=message.encode("utf-8"), headers=headers, timeout=30)
        print("ntfy:", r.status_code)
        return r.status_code == 200
    except Exception as e:
        print("ntfy notification failed:", e)
        return False


# ---------- Optional Telegram redirect / legacy notifications ----------
def tg_api(method, **payload):
    """Call Telegram Bot API with retries."""
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/{method}"
    last_error = None
    for attempt in range(3):
        try:
            r = requests.post(url, data=payload, timeout=60)
            if r.status_code == 429:
                wait = r.json().get("parameters", {}).get("retry_after", 5)
                print(f"Telegram asks to wait {wait}s")
                time.sleep(min(int(wait), 30) + 1)
                continue
            print(method, r.status_code)
            if r.status_code != 200:
                raise RuntimeError(f"Telegram error: {r.text[:300]}")
            return r.json()
        except requests.exceptions.RequestException as e:
            last_error = e
            print(f"{method}: network problem (try {attempt + 1}/3): {type(e).__name__}")
            time.sleep(4 * (attempt + 1))
    raise RuntimeError(f"Telegram failed after 3 tries: {last_error}")


def send_telegram_redirect(title, summary, click_url):
    """Send one compact Telegram alert with an Open App button so Telegram redirects to the mobile app."""
    if not (TELEGRAM_TOKEN and CHAT_ID) or TELEGRAM_MODE == "off":
        return False
    text = f"<b>{html.escape(title)}</b>\n{html.escape(summary)}"
    payload = {"chat_id": CHAT_ID, "text": text, "parse_mode": "HTML"}
    if click_url:
        payload["reply_markup"] = json.dumps({
            "inline_keyboard": [[{"text": "📱 Open Vocabpil App", "url": click_url}]]
        })
    try:
        tg_api("sendMessage", **payload)
        return True
    except Exception as e:
        print("Telegram redirect alert failed:", e)
        return False


def send(text):
    chunks, cur = [], ""
    for line in text.split("\n"):
        if len(cur) + len(line) + 1 > 3800 and cur:
            chunks.append(cur)
            cur = ""
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur)
    for c in chunks:
        tg_api("sendMessage", chat_id=CHAT_ID, text=c.strip())


def short_meaning(en):
    en = str(en).strip()
    for sep in (" / ", ";", " ("):
        if sep in en:
            en = en.split(sep)[0].strip()
    return en


def word_table(words):
    pairs = [(str(w["de"]).strip(), short_meaning(w["en"])) for w in words]
    width = max(len(de) for de, _ in pairs) + 2
    if all(width + len(en) <= 32 for _, en in pairs):
        rows = [de.ljust(width) + en for de, en in pairs]
        return "<pre>" + html.escape("\n".join(rows), quote=False) + "</pre>"
    e = lambda x: html.escape(x, quote=False)
    return "\n\n".join(f"<b>{e(de)}</b>\n→ {e(en)}" for de, en in pairs)


def example_list(words):
    e = lambda x: html.escape(str(x), quote=False)
    items = []
    for n, w in enumerate(words, 1):
        item = f"<i>{n}. {e(w['example'])}</i>"
        if w.get("example_en"):
            item += f"\n\n{e(w['example_en'])}"
        items.append(item)
    return "\n\n\n".join(items)


def send_quiz(level, questions):
    for q in questions:
        options = [str(o)[:100] for o in q["options"]][:10]
        try:
            correct = int(q["answer"])
        except Exception:
            continue
        if len(options) < 2 or not 0 <= correct < len(options):
            continue
        order = list(range(len(options)))
        random.shuffle(order)
        tg_api(
            "sendPoll",
            chat_id=CHAT_ID,
            question=f"[{level}] {q['q']}"[:300],
            options=json.dumps([options[i] for i in order], ensure_ascii=False),
            type="quiz",
            correct_option_id=order.index(correct),
            is_anonymous="false",
        )


def _should_send_full_telegram():
    if not (TELEGRAM_TOKEN and CHAT_ID) or TELEGRAM_MODE == "off":
        return False
    if TELEGRAM_MODE == "full":
        return True
    if TELEGRAM_MODE == "link":
        return False
    # auto: redirect to app whenever APP_URL is configured; otherwise legacy full Telegram only if no ntfy
    return not bool(APP_URL) and not bool(NTFY_TOPIC)


# ---------- Automation slots ----------
def run_words(slot, today):
    """Generate/save daily words for the mobile app and notify/redirect."""
    data = load_data()
    words, created = slot_words(slot, today, data)
    update_meta(data, latest_date=today.isoformat(), latest_slot=slot, latest_action=slot)

    label = {"morning": "Morning", "afternoon": "Afternoon", "night": "Night"}[slot]
    topic = words[0].get("topic", "mixed") if words else ""
    preview = ", ".join(w["de"] for w in words[:4])
    click_url = build_app_link(tab="today", date=today.isoformat(), slot=slot)

    send_ntfy(
        title=f"Vocabpil · {label} ({len(words)} words)",
        message=f"Topic: {topic}\n{preview}...",
        click_url=click_url,
    )

    if _should_send_full_telegram():
        icon = {"morning": "🌅 Good morning", "afternoon": "☀️ Good afternoon", "night": "🌙 Good evening"}[slot]
        head = f"<b>{icon}, Vocabpil</b>"
        if topic:
            head += f"\n<i>Topic: {html.escape(topic, quote=False)}</i>"
        messages = []
        for lv in LEVELS:
            lw = [w for w in words if w.get("level") == lv]
            if lw:
                messages.append(
                    f"{LEVEL_ICON[lv]} <b>{lv} · {LEVEL_NAME[lv]}</b>\n\n"
                    f"{word_table(lw)}\n\n{example_list(lw)}"
                )
        if messages:
            messages[0] = head + "\n\n════════════════\n\n" + messages[0]
        for m in messages:
            tg_api("sendMessage", chat_id=CHAT_ID, text=m, parse_mode="HTML")
            time.sleep(0.7)
    elif TELEGRAM_TOKEN and CHAT_ID and TELEGRAM_MODE != "off":
        send_telegram_redirect(
            f"Vocabpil {label} Ready",
            f"{len(words)} new German words ({topic}): {preview}...",
            click_url,
        )

    return {"date": today.isoformat(), "slot": slot, "topic": topic, "created": created, "words": words}


def run_sunday_revision(today):
    """Prepare weekly revision data for the mobile app and notify/redirect."""
    data = load_data()
    words = week_words(today, data)
    if not words:
        print("No words from this week yet.")
        update_meta(data, latest_action="sunday_revision")
        return {"date": today.isoformat(), "count": 0, "words": []}

    stories = load_stories()
    by_level = {lv: [w for w in words if w.get("level") == lv] for lv in LEVELS}
    stories["revisions"][today.isoformat()] = {
        "date": today.isoformat(),
        "total_words": len(words),
        "counts": {lv: len(lw) for lv, lw in by_level.items()},
        "generated_at": dt.datetime.now(TZ).isoformat(timespec="seconds"),
    }
    save_stories(stories)
    update_meta(data, stories, latest_action="sunday_revision")

    click_url = build_app_link(tab="sunday", view="revision", date=today.isoformat())
    send_ntfy(
        title=f"Vocabpil · Weekly Revision ({len(words)} words)",
        message="Review this week's A1–B2 German words inside the app.",
        click_url=click_url,
        tags="repeat,de",
    )

    if _should_send_full_telegram():
        send(f"🔁 Weekly revision - {len(words)} words")
        for lv in LEVELS:
            lw = by_level[lv]
            if lw:
                send(
                    f"{LEVEL_ICON[lv]} {lv} - {LEVEL_NAME[lv]} ({len(lw)} words)\n\n"
                    + "\n".join(f"{w['de']} — {w['en']}" for w in lw)
                )
    elif TELEGRAM_TOKEN and CHAT_ID and TELEGRAM_MODE != "off":
        send_telegram_redirect(
            "Vocabpil Weekly Revision Ready",
            f"Review {len(words)} German words from this week.",
            click_url,
        )

    return {"date": today.isoformat(), "count": len(words), "words": words}


def run_sunday_story(today):
    """Generate Sunday stories + interactive quizzes for the mobile app and notify/redirect."""
    data = load_data()
    words = week_words(today, data)
    if not words:
        print("No words from this week yet.")
        update_meta(data, latest_action="sunday_story")
        return {"date": today.isoformat(), "levels": {}}

    stories = load_stories()
    day_key = today.isoformat()
    day_stories = stories["stories"].setdefault(day_key, {})

    for lv in LEVELS:
        if lv in day_stories and day_stories[lv].get("story"):
            continue
        lw = [w for w in words if w.get("level") == lv]
        if not lw:
            continue
        pick = random.sample(lw, min(15, len(lw)))
        pairs = [f"{w['de']} = {w['en']}" for w in pick]
        try:
            generated = ask_gemini(
                f"Write a short German story (about 100 words, CEFR level {lv}) that uses as many of "
                f"these words as possible: {pairs}. Then write 3 multiple-choice questions (3 options each) "
                "that test the meaning of some of these words. Return JSON exactly like: "
                '{"story":"...","english":"English translation of the story",'
                '"quiz":[{"q":"What does \'der Tisch\' mean?","options":["table","door","book"],"answer":0}]}'
            )
            day_stories[lv] = {
                "level": lv,
                "story": generated.get("story", ""),
                "english": generated.get("english", ""),
                "quiz": generated.get("quiz", []),
                "used_words": [w["de"] for w in pick],
            }
        except Exception as e:
            print(f"Story for {lv} failed:", e)

    save_stories(stories)
    update_meta(data, stories, latest_action="sunday_story")

    click_url = build_app_link(tab="sunday", view="story", date=day_key)
    send_ntfy(
        title="Vocabpil · Sunday Story & Quiz Ready!",
        message=f"Read today's German stories & take the quiz ({len(day_stories)} levels).",
        click_url=click_url,
        tags="book,quiz,de",
    )

    if _should_send_full_telegram():
        send("📖 Sunday story time! One short story and a small quiz for each level.")
        for lv in LEVELS:
            item = day_stories.get(lv)
            if not item:
                continue
            send(f"{LEVEL_ICON[lv]} {lv} story\n\n{item['story']}")
            send(f"🇬🇧 {lv} translation:\n\n{item['english']}")
            send_quiz(lv, item.get("quiz", []))
    elif TELEGRAM_TOKEN and CHAT_ID and TELEGRAM_MODE != "off":
        send_telegram_redirect(
            "Vocabpil Sunday Story & Quiz Ready",
            f"Read stories and test yourself across {len(day_stories)} CEFR levels.",
            click_url,
        )

    return {"date": day_key, "levels": day_stories}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    slot = args[0] if args else ""

    today = dt.datetime.now(TZ).date()
    weekday = today.weekday()  # Monday = 0 ... Sunday = 6
    print(f"Today (IST): {today}, weekday={weekday}, slot={slot}")

    if slot in SLOTS:
        if weekday == 6 and not force:
            print("Sunday: no new daily words today.")
            return
        run_words(slot, today)
    elif slot == "sunday_revision":
        if weekday != 6 and not force:
            print("Not Sunday. Use --force to test.")
            return
        run_sunday_revision(today)
    elif slot == "sunday_story":
        if weekday != 6 and not force:
            print("Not Sunday. Use --force to test.")
            return
        run_sunday_story(today)
    elif slot == "sync":
        meta = sync_docs_data()
        print("Synced docs/data:", json.dumps(meta))
    elif slot == "check":
        print("Vocabpil app automation ready. Existing words:", len(known_german(load_data())))
    else:
        sys.exit("Use: morning | afternoon | night | sunday_revision | sunday_story | sync")


if __name__ == "__main__":
    main()

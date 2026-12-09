"""
Vocabpil - a free Telegram bot that sends fresh German-English vocabulary.

EVERY message (morning, afternoon, night, Mon-Sat) has 4 sections:
    A1 : 3 new words
    A2 : 3 new words
    B1 : 3 new words
    B2 : 3 new words
So each message = 12 new words, each day = 36 new words.

Each message is sent as 4 short messages (one per level): a word table + numbered examples.

Sunday: revision of the week's words (grouped by level), then one story + quiz per level.

New words are created by Google Gemini (free tier) and saved in data/words.json,
so a word is never sent twice.

Usage:  python vocabpil.py morning | afternoon | night | sunday_revision | sunday_story
Add --force to run a slot on any day (handy for testing).
"""
import html
import json
import os
import random
import sys
import time
import datetime as dt
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

BASE = Path(__file__).parent
DATA_FILE = BASE / "data" / "words.json"


def load_env():
    """Read the .env file (used when you run on your own PC)."""
    p = BASE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


load_env()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
CHAT_ID = os.getenv("CHAT_ID", "")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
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


# ---------- saved words ----------
def load_data():
    if DATA_FILE.exists():
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    return {"days": {}}


def save_data(data):
    DATA_FILE.parent.mkdir(exist_ok=True)
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def known_german(data):
    return {w["de"].strip().lower() for ws in data["days"].values() for w in ws}


# ---------- Gemini (free AI) ----------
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
        except Exception as e:  # try again after a short wait
            last_error = e
            print(f"Attempt {attempt + 1} failed: {e}")
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Gemini failed 3 times: {last_error}")


def generate_slot_words(data, topic):
    """One AI request that returns new words for ALL levels (A1, A2, B1, B2)."""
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
        if isinstance(result, list):  # in case the AI sends a flat list with a "level" field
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
    """The 12 words of one slot. Created once; if the slot runs again the same words are reused."""
    day = data["days"].setdefault(today.isoformat(), [])
    existing = [w for w in day if w.get("slot") == slot]
    if len(existing) >= WORDS_PER_SLOT:
        return existing
    topic = random.choice(TOPICS)
    new = generate_slot_words(data, topic)
    for w in new:
        w.update(slot=slot, topic=topic)
    day[:] = [w for w in day if w.get("slot") != slot] + new
    save_data(data)
    return new


def week_words(today, data):
    """Words from the last 6 days (Monday to Saturday when run on Sunday)."""
    out = []
    for back in range(6, 0, -1):
        d = (today - dt.timedelta(days=back)).isoformat()
        out += data["days"].get(d, [])
    return out


# ---------- Telegram ----------
def tg_api(method, **payload):
    """Call Telegram. Tries up to 3 times if the internet is slow or Telegram times out."""
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/{method}"
    last_error = None
    for attempt in range(3):
        try:
            r = requests.post(url, data=payload, timeout=60)
            if r.status_code == 429:  # Telegram says: too many messages, wait
                wait = r.json().get("parameters", {}).get("retry_after", 5)
                print(f"Telegram asks to wait {wait}s")
                time.sleep(min(int(wait), 30) + 1)
                continue
            print(method, r.status_code)
            if r.status_code != 200:
                raise RuntimeError(f"Telegram error: {r.text[:300]}")
            return r.json()
        except requests.exceptions.RequestException as e:  # network problem: try again
            last_error = e
            print(f"{method}: network problem (try {attempt + 1}/3): {type(e).__name__}")
            time.sleep(4 * (attempt + 1))
    raise RuntimeError(f"Telegram failed after 3 tries: {last_error}")


def send(text):
    """Send text; long text is split at line breaks (Telegram limit is 4096 characters)."""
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
    """Keep the table narrow on a phone: use only the first meaning."""
    en = str(en).strip()
    for sep in (" / ", ";", " ("):
        if sep in en:
            en = en.split(sep)[0].strip()
    return en


def word_table(words):
    """Short words: neat two-column table (monospace).
    Long words (too wide for a phone): normal text, German in bold with the meaning below - no code box."""
    pairs = [(str(w["de"]).strip(), short_meaning(w["en"])) for w in words]
    width = max(len(de) for de, _ in pairs) + 2
    if all(width + len(en) <= 32 for _, en in pairs):
        rows = [de.ljust(width) + en for de, en in pairs]
        return "<pre>" + html.escape("\n".join(rows), quote=False) + "</pre>"
    e = lambda x: html.escape(x, quote=False)
    return "\n\n".join(f"<b>{e(de)}</b>\n→ {e(en)}" for de, en in pairs)


def example_list(words):
    """Numbered examples: German (italic), a blank line, then English. Bigger gap between examples."""
    e = lambda x: html.escape(str(x), quote=False)
    items = []
    for n, w in enumerate(words, 1):
        item = f"<i>{n}. {e(w['example'])}</i>"
        if w.get("example_en"):
            item += f"\n\n{e(w['example_en'])}"   # blank line between German and English
        items.append(item)
    return "\n\n\n".join(items)                   # two blank lines between examples


def format_word(w):
    line = f"🇩🇪 {w['de']}  →  🇬🇧 {w['en']}\n   {w['example']}"
    if w.get("example_en"):
        line += f"\n   ({w['example_en']})"
    return line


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
        random.shuffle(order)  # so the right answer is not always first
        tg_api("sendPoll", chat_id=CHAT_ID, question=f"[{level}] {q['q']}"[:300],
               options=json.dumps([options[i] for i in order], ensure_ascii=False), type="quiz",
               correct_option_id=order.index(correct), is_anonymous="false")


# ---------- slots ----------
def run_words(slot, today):
    """One short message per level (A1, A2, B1, B2): a word table, then numbered example sentences."""
    words = slot_words(slot, today, load_data())
    icon = {"morning": "🌅 Good morning", "afternoon": "☀️ Good afternoon", "night": "🌙 Good evening"}[slot]
    topic = words[0].get("topic", "")
    head = f"<b>{icon}, Vocabpil</b>"
    if topic:
        head += f"\n<i>Topic: {html.escape(topic, quote=False)}</i>"
    messages = []
    for lv in LEVELS:
        lw = [w for w in words if w.get("level") == lv]
        if lw:
            messages.append(f"{LEVEL_ICON[lv]} <b>{lv} · {LEVEL_NAME[lv]}</b>\n\n"
                            f"{word_table(lw)}\n\n{example_list(lw)}")
    if messages:
        messages[0] = head + "\n\n════════════════\n\n" + messages[0]
    for m in messages:
        tg_api("sendMessage", chat_id=CHAT_ID, text=m, parse_mode="HTML")
        time.sleep(0.7)  # keeps the messages in the right order


def run_sunday_revision(today):
    words = week_words(today, load_data())
    if not words:
        print("No words from this week yet.")
        return
    send(f"🔁 Weekly revision - {len(words)} words")
    for lv in LEVELS:
        lw = [w for w in words if w.get("level") == lv]
        if lw:
            send(f"{LEVEL_ICON[lv]} {lv} - {LEVEL_NAME[lv]} ({len(lw)} words)\n\n" +
                 "\n".join(f"{w['de']} — {w['en']}" for w in lw))


def run_sunday_story(today):
    words = week_words(today, load_data())
    if not words:
        print("No words from this week yet.")
        return
    send("📖 Sunday story time! One short story and a small quiz for each level.")
    for lv in LEVELS:
        lw = [w for w in words if w.get("level") == lv]
        if not lw:
            continue
        pick = random.sample(lw, min(15, len(lw)))
        pairs = [f"{w['de']} = {w['en']}" for w in pick]
        try:
            data = ask_gemini(
                f"Write a short German story (about 100 words, CEFR level {lv}) that uses as many of "
                f"these words as possible: {pairs}. Then write 3 multiple-choice questions (3 options each) "
                "that test the meaning of some of these words. Return JSON exactly like: "
                '{"story":"...","english":"English translation of the story",'
                '"quiz":[{"q":"What does \'der Tisch\' mean?","options":["table","door","book"],"answer":0}]}'
            )
            send(f"{LEVEL_ICON[lv]} {lv} story\n\n{data['story']}")
            send(f"🇬🇧 {lv} translation:\n\n{data['english']}")
            send_quiz(lv, data["quiz"])
        except Exception as e:
            print(f"Story for {lv} failed:", e)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    slot = args[0] if args else ""
    if not (TELEGRAM_TOKEN and CHAT_ID):
        sys.exit("TELEGRAM_TOKEN or CHAT_ID is missing. Check your .env file.")

    today = dt.datetime.now(TZ).date()
    weekday = today.weekday()  # Monday = 0 ... Sunday = 6
    print(f"Today (India time): {today}, weekday={weekday}, slot={slot}")

    if slot in SLOTS:
        if weekday == 6 and not force:
            print("Sunday: no new words today.")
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
    elif slot == "check":
        print("Nothing to check any more.")
    else:
        sys.exit("Use: morning | afternoon | night | sunday_revision | sunday_story")


if __name__ == "__main__":
    main()
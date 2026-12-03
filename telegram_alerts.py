
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from html import escape

DATA_FILE = Path("data/contests.json")
NOTIFIED_FILE = Path("data/notified.json")

MIN_SCORE = 75

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]


def load_contests():
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))

    if isinstance(data, list):
        return data

    return data.get("contests", [])


def send_message(message):
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    payload = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true"
    }).encode()

    request = urllib.request.Request(url, data=payload)

    with urllib.request.urlopen(request, timeout=20) as response:
        result = json.loads(response.read().decode())

        if not result.get("ok"):
            raise RuntimeError("Échec de l'envoi Telegram")


contests = load_contests()

NOTIFIED_FILE.parent.mkdir(parents=True, exist_ok=True)

if NOTIFIED_FILE.exists():
    notified = set(
        json.loads(NOTIFIED_FILE.read_text(encoding="utf-8"))
    )
else:
    notified = {
        contest["id"]
        for contest in contests
        if contest.get("id")
    }

    NOTIFIED_FILE.write_text(
        json.dumps(sorted(notified), indent=2),
        encoding="utf-8"
    )

    print("Historique initialisé.")
    raise SystemExit(0)


new_ids = set()

eligible = [
    contest for contest in contests
    if contest.get("priority_rank") in (1, 2)
    and (contest.get("interest_score") or 0) >= MIN_SCORE
]

eligible.sort(
    key=lambda contest: (
        contest.get("priority_rank", 4),
        -(contest.get("interest_score") or 0)
    )
)

for contest in eligible:
    contest_id = contest.get("id")

    if not contest_id or contest_id in notified:
        continue

    new_ids.add(contest_id)

    title = escape(contest.get("title", "Concours sans titre"))
    category = escape(contest.get("category", "Autre"))
    priority = escape(contest.get("priority", ""))
    score = contest.get("interest_score", 0)
    probability = contest.get("theoretical_probability_percent")
    link = escape(contest.get("url", ""), quote=True)

    message = (
        "🎁 <b>AVENT HUNTER — NOUVEAU CONCOURS</b>\n\n"
        f"🏆 <b>{priority}</b>\n"
        f"<b>{title}</b>\n\n"
        f"📊 Score : {score}/100\n"
        f"🍀 Chances estimées : {probability}%\n"
        f"📁 Catégorie : {category}\n\n"
        f'<a href="{link}">Voir le concours</a>'
    )

    send_message(message)
    print(f"Alerte envoyée : {title}")

notified.update(new_ids)

NOTIFIED_FILE.write_text(
    json.dumps(sorted(notified), ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print(f"Concours prioritaires : {len(eligible)}")
print(f"Nouvelles alertes envoyées : {len(new_ids)}")

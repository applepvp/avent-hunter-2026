
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from html import escape

DATA_FILE = Path("data/contests.json")
NOTIFIED_FILE = Path("data/notified.json")

MIN_SCORE = 0
MAX_ALERTS_PER_RUN = 30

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
    if (contest.get("interest_score") or 0) >= MIN_SCORE
]

eligible.sort(
    key=lambda contest: (
        0 if contest.get("local_eligible") else 1,
        -(contest.get("interest_score") or 0)
    )
)

new_ids = set()
sent_this_run = 0

for contest in eligible:
    if sent_this_run >= MAX_ALERTS_PER_RUN:
        break

    contest_id = contest.get("id")
    if not contest_id or contest_id in notified:
        continue

    title = escape(contest.get("title", "Concours sans titre"))
    category = escape(contest.get("category", "Autre"))
    score = contest.get("interest_score", 0)
    probability = contest.get("theoretical_probability_percent")
    probability_text = f"{probability}%" if probability is not None else "non calculables (statistiques absentes)"
    prize = contest.get("prize_value_eur")
    prize_text = f"\n🎁 Valeur détectée : {prize} €" if prize is not None else ""
    local_text = ""
    if contest.get("local_eligible"):
        local_text = (
            f"\n📍 Local : {escape(str(contest.get('local_place') or ''))}"
            f" à {contest.get('local_distance_km')} km de "
            f"{escape(str(contest.get('local_reference_city') or ''))}"
        )
    instagram_post = contest.get("instagram_url")
    instagram_profile = contest.get("instagram_profile_url")
    direct_instagram = instagram_post or instagram_profile

    # Pour les fiches de l'agrégateur Instagram, ne plus envoyer le lien du blog
    # si aucun lien Instagram direct n'a pu être extrait : la fiche sera réessayée.
    if contest.get("source") == "JeuxConcoursGratuits" and not direct_instagram:
        continue

    destination = direct_instagram or contest.get("url", "")
    link = escape(destination, quote=True)
    link_label = (
        "Ouvrir la publication Instagram" if instagram_post
        else "Ouvrir le compte Instagram" if instagram_profile
        else "Ouvrir le concours"
    )

    message = (
        "🎁 <b>AVENT HUNTER — NOUVEAU CONCOURS</b>\n\n"
        f"<b>{title}</b>\n"
        f"📊 Score d'intérêt : {score}/100\n"
        f"🍀 Chances : {probability_text}"
        f"{prize_text}{local_text}\n"
        f"📁 Catégorie : {category}\n"
        f"🔎 Source : {escape(str(contest.get('source', 'Inconnue')))}\n\n"
        f'<a href="{link}">{link_label}</a>'
    )

    send_message(message)
    new_ids.add(contest_id)
    sent_this_run += 1
    print(f"Alerte envoyée : {title}")

notified.update(new_ids)

NOTIFIED_FILE.write_text(
    json.dumps(sorted(notified), ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print(f"Concours pouvant être alertés : {len(eligible)}")
print(f"Nouvelles alertes envoyées : {len(new_ids)} / maximum {MAX_ALERTS_PER_RUN} par passage")

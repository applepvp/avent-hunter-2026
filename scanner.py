
import json
import re
import hashlib
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from html import unescape

ROOT = Path(__file__).parent
CONFIG_FILE = ROOT / "config.json"
DATA_DIR = ROOT / "data"
OUTPUT_FILE = DATA_DIR / "contests.json"

HEADERS = {"User-Agent": "AventHunter2026/2.0 (public RSS scanner)"}

CATEGORIES = {
    "High-tech": ["iphone", "samsung", "ordinateur", "pc", "console",
                  "playstation", "xbox", "nintendo", "téléphone"],
    "Argent et bons d'achat": ["argent", "euro", "euros", "bon d'achat",
                               "carte cadeau", "gift card", "chèque cadeau"],
    "Voyages et séjours": ["voyage", "séjour", "week-end", "hôtel",
                           "vacances", "billet d'avion"],
    "Électroménager": ["aspirateur", "robot", "cafetière", "air fryer",
                       "lave-linge", "réfrigérateur"],
    "Jeux vidéo": ["jeu vidéo", "gaming", "steam", "manette", "jeu"],
    "Autres": []
}

def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default

def fetch(url):
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read()

def google_url(query):
    params = urllib.parse.urlencode({
        "q": query, "hl": "fr", "gl": "FR", "ceid": "FR:fr"
    })
    return "https://news.google.com/rss/search?" + params

def bing_url(query):
    return "https://www.bing.com/news/search?format=rss&" + urllib.parse.urlencode({"q": query})

def reddit_url(query):
    params = urllib.parse.urlencode({"q": query, "sort": "new", "t": "month"})
    return "https://www.reddit.com/search.rss?" + params

def classify(text):
    lower = text.lower()
    for category, keywords in CATEGORIES.items():
        if any(word in lower for word in keywords):
            return category
    return "Autres"

def basic_score(text):
    lower = text.lower()
    points = 0
    for word in ["concours", "gagner", "cadeau", "tirage au sort",
                 "calendrier de l'avent", "participer"]:
        if word in lower:
            points += 10
    for word in ["instagram", "2026", "gratuit"]:
        if word in lower:
            points += 5
    return min(points, 100)

def extract_count(text, patterns):
    """Extrait un nombre uniquement si un libellé explicite est présent."""
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            raw = match.group(1).lower().replace(" ", "").replace(",", ".")
            try:
                if raw.endswith("k"):
                    return int(float(raw[:-1]) * 1000)
                return int(float(raw))
            except ValueError:
                pass
    return None

def extract_statistics(text):
    comments = extract_count(text, [
        r"([\d\s.,]+k?)\s*commentaires?",
        r"([\d\s.,]+k?)\s*comments?"
    ])

    winners = extract_count(text, [
        r"([\d\s.,]+k?)\s*gagnants?",
        r"([\d\s.,]+k?)\s*winners?",
        r"([\d\s.,]+k?)\s*personnes\s+à\s+gagner"
    ])

    return comments, winners

def competition_analysis(comments, winners):
    if comments is None or winners is None or comments <= 0 or winners <= 0:
        return {
            "competition_level": "Inconnue",
            "theoretical_probability": None,
            "competition_score": None,
            "statistics_reliable": False
        }

    # Hypothèse simplificatrice : un commentaire = un participant.
    probability = min(100, (winners / comments) * 100)

    if probability >= 5:
        level = "Faible"
    elif probability >= 1:
        level = "Modérée"
    elif probability >= 0.1:
        level = "Élevée"
    else:
        level = "Très élevée"

    # Score de concurrence : 100 = concurrence faible.
    score = min(100, max(0, round(probability * 10)))

    return {
        "competition_level": level,
        "theoretical_probability": round(probability, 4),
        "competition_score": score,
        "statistics_reliable": False
    }

def interest_score(base, comments, winners):
    score = min(50, base)

    if comments is not None and winners is not None:
        analysis = competition_analysis(comments, winners)
        if analysis["competition_score"] is not None:
            score += round(analysis["competition_score"] * 0.5)

    return min(100, score)

def parse_feed(content, source):
    root = ET.fromstring(content)
    entries = root.findall(".//item")
    if not entries:
        entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    results = []

    for item in entries:
        def get(tag):
            node = item.find(tag)
            if node is None:
                node = item.find("{http://www.w3.org/2005/Atom}" + tag)
            return (node.text or "").strip() if node is not None else ""

        title = get("title")
        link = get("link")

        if not link:
            node = item.find("{http://www.w3.org/2005/Atom}link")
            if node is not None:
                link = node.attrib.get("href", "")

        description = get("description") or get("summary")

        if not title or not link:
            continue

        description = unescape(re.sub(r"<[^>]+>", " ", description))
        text = title + " " + description

        comments, winners = extract_statistics(text)
        analysis = competition_analysis(comments, winners)

        results.append({
            "id": hashlib.sha256(link.encode()).hexdigest()[:16],
            "title": title,
            "url": link,
            "description": description[:1000],
            "source": source,
            "category": classify(text),
            "score": basic_score(text),
            "interest_score": interest_score(
                basic_score(text), comments, winners
            ),
            "comments_count": comments,
            "winners_count": winners,
            "competition_level": analysis["competition_level"],
            "theoretical_probability_percent":
                analysis["theoretical_probability"],
            "statistics_reliable": analysis["statistics_reliable"],
            "status": "À vérifier",
            "found_at": datetime.now(timezone.utc).isoformat()
        })

    return results

def main():
    config = load_json(CONFIG_FILE, {})
    DATA_DIR.mkdir(exist_ok=True)

    previous = load_json(OUTPUT_FILE, [])
    if not isinstance(previous, list):
        previous = []

    by_url = {
        item.get("url"): item
        for item in previous
        if isinstance(item, dict) and item.get("url")
    }

    sources = config.get("sources", {})
    queries = config.get("search_queries", [])
    found = 0

    for query in queries:
        feeds = []

        if sources.get("google_news", True):
            feeds.append(("Google News", google_url(query)))
        if sources.get("bing_news", True):
            feeds.append(("Bing News", bing_url(query)))
        if sources.get("reddit", True):
            feeds.append(("Reddit", reddit_url(query)))

        for source, url in feeds:
            try:
                content = fetch(url)
                for item in parse_feed(content, source):
                    if item["url"] not in by_url:
                        by_url[item["url"]] = item
                        found += 1
            except Exception as error:
                print(f"[ERREUR] {source} / {query}: {error}")

    results = list(by_url.values())

    # Recalcul des scores pour les anciens résultats également.
    for item in results:
        comments = item.get("comments_count")
        winners = item.get("winners_count")
        base = item.get("score", 0)

        analysis = competition_analysis(comments, winners)
        item["interest_score"] = interest_score(base, comments, winners)
        item["competition_level"] = analysis["competition_level"]
        item["theoretical_probability_percent"] = analysis["theoretical_probability"]
        item["statistics_reliable"] = analysis["statistics_reliable"]

    results.sort(
        key=lambda item: item.get("interest_score", 0),
        reverse=True
    )

    maximum = int(config.get("max_results", 300))
    results = results[:maximum]

    OUTPUT_FILE.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(f"Analyse terminée : {found} nouveaux résultats.")
    print(f"Total enregistré : {len(results)}")

if __name__ == "__main__":
    main()


import json
import re
import hashlib
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
CONFIG_FILE = ROOT / "config.json"
DATA_DIR = ROOT / "data"
OUTPUT_FILE = DATA_DIR / "contests.json"

HEADERS = {
    "User-Agent": "AventHunter2026/1.0 (public RSS scanner)"
}

CATEGORIES = {
    "High-tech": ["iphone", "samsung", "ordinateur", "pc", "ordinateur portable",
                  "console", "playstation", "xbox", "nintendo", "téléphone"],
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
        "q": query,
        "hl": "fr",
        "gl": "FR",
        "ceid": "FR:fr"
    })
    return "https://news.google.com/rss/search?" + params

def bing_url(query):
    params = urllib.parse.urlencode({"q": query})
    return "https://www.bing.com/news/search?format=rss&" + params

def reddit_url(query):
    params = urllib.parse.urlencode({"q": query, "sort": "new", "t": "month"})
    return "https://www.reddit.com/search.rss?" + params

def classify(text):
    lower = text.lower()
    for category, keywords in CATEGORIES.items():
        if any(keyword in lower for keyword in keywords):
            return category
    return "Autres"

def score(text):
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

        text = title + " " + description
        identifier = hashlib.sha256(link.encode()).hexdigest()[:16]

        results.append({
            "id": identifier,
            "title": title,
            "url": link,
            "description": re.sub(r"<[^>]+>", " ", description)[:1000],
            "source": source,
            "category": classify(text),
            "score": score(text),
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

    by_url = {item.get("url"): item for item in previous if item.get("url")}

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
    results.sort(key=lambda item: item.get("score", 0), reverse=True)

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

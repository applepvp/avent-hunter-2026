
import json
import re
import hashlib
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
import time

from datetime import datetime, timezone
from pathlib import Path
from html import unescape

ROOT = Path(__file__).parent
CONFIG_FILE = ROOT / "config.json"
DATA_DIR = ROOT / "data"
OUTPUT_FILE = DATA_DIR / "contests.json"
GEOCACHE_FILE = DATA_DIR / "geocache.json"
GEO_CACHE = {}

HEADERS = {
    "User-Agent": "AventHunter2026/3.0 (public RSS scanner)"
}

MIN_INTEREST_SCORE = 75

# Coordonnées approximatives des 9 villes de référence.
LOCAL_CENTERS = {
    "Tarbes": (43.2327, -0.0781),
    "Saint-Gaudens": (43.1080, 0.7240),
    "Toulouse": (43.6045, 1.4440),
    "Agen": (44.2049, 0.6210),
    "Auch": (43.6460, 0.5880),
    "Cahors": (44.4475, 1.4400),
    "Rocamadour": (44.7990, 1.6180),
    "Souillac": (44.8970, 1.4770),
    "Gaillac": (43.9010, 1.8960)
}

# Bonus de pertinence : ce sont des points de classement, pas des chances de gagner.
LOCAL_BONUSES = {
    "local_city": 30,
    "local_business": 20,
    "coffee_specialist": 25,
    "gift_card": 15
}

LOCAL_BUSINESS_KEYWORDS = [
    "restaurant", "mcdonald", "fast-food", "fast food",
    "torréfacteur", "torrefacteur", "coffee shop", "café", "cafe",
    "magasin indépendant", "commerce local", "boutique", "artisan",
    "commerçant", "commerce", "boulangerie", "pâtisserie",
    "librairie", "fleuriste", "épicerie", "garage", "concessionnaire"
]

COFFEE_KEYWORDS = [
    "café", "cafe", "coffee", "torréfacteur", "torrefacteur",
    "café en grains", "coffee shop", "brûlerie", "brulerie"
]

GIFT_CARD_KEYWORDS = [
    "carte cadeau", "bon cadeau", "bon d'achat", "chèque cadeau",
    "cheque cadeau", "gift card", "voucher"
]

CATEGORIES = {
    "High-tech": [
        "iphone", "samsung", "ordinateur", "pc", "console",
        "playstation", "xbox", "nintendo", "téléphone",
        "smartphone", "tablette", "airpods"
    ],
    "Argent et bons d'achat": [
        "argent", "euro", "euros", "bon d'achat",
        "carte cadeau", "gift card", "chèque cadeau"
    ],
    "Voyages et séjours": [
        "voyage", "séjour", "week-end", "hôtel",
        "vacances", "billet d'avion", "croisière"
    ],
    "Électroménager": [
        "aspirateur", "robot", "cafetière", "air fryer",
        "lave-linge", "réfrigérateur"
    ],
    "Jeux vidéo": [
        "jeu vidéo", "gaming", "steam", "manette",
        "playstation", "xbox", "nintendo"
    ],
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




def extract_instagram_links(html):
    """Extrait les liens Instagram directs présents dans une fiche concours."""
    if not html:
        return None, None
    decoded = unescape(html).replace("\\/", "/")
    urls = re.findall(
        r'''https?://(?:www\.)?instagram\.com/[A-Za-z0-9._/-]+/?(?:\?[^\s"'<>]*)?''',
        decoded,
        re.IGNORECASE
    )
    post_url = None
    profile_url = None
    for raw in urls:
        url = raw.rstrip(".,;:!?)")
        url = url.split("&amp;")[0]
        path = urllib.parse.urlparse(url).path.strip("/")
        if not path or path.lower().startswith(("accounts/", "explore/", "about/")):
            continue
        parts = path.split("/")
        if parts[0].lower() in {"p", "reel", "reels", "tv"} and len(parts) > 1:
            post_url = "https://www.instagram.com/" + "/".join(parts[:2]) + "/"
            break
        if profile_url is None and len(parts) == 1:
            profile_url = "https://www.instagram.com/" + parts[0] + "/"
    return post_url, profile_url


def enrich_instagram_link(contest_url):
    """Ouvre la fiche agrégateur et cherche son lien Instagram d'origine."""
    try:
        html = fetch(contest_url).decode("utf-8", errors="replace")
        return extract_instagram_links(html)
    except Exception as error:
        print(f"[INSTAGRAM] Impossible d'extraire le lien depuis {contest_url}: {error}")
        return None, None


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
    params = urllib.parse.urlencode({
        "q": query,
        "sort": "new",
        "t": "month"
    })
    return "https://www.reddit.com/search.rss?" + params


def classify(text):
    lower = text.lower()

    for category, keywords in CATEGORIES.items():
        if any(word in lower for word in keywords):
            return category

    return "Autres"


def basic_score(text):
    """
    Score d'intérêt sur 100.
    Ce score mesure la pertinence du concours,
    pas les chances de gagner.
    """
    lower = text.lower()
    score = 0

    rules = {
        "concours": 20,
        "jeu concours": 10,
        "gagner": 15,
        "cadeau": 10,
        "tirage au sort": 15,
        "participer": 5,
        "instagram": 5,
        "gratuit": 5,
        "lot": 5,
        "règlement": 3,
        "date limite": 3,
        "ouvert": 3
    }

    for keyword, points in rules.items():
        if keyword in lower:
            score += points

    return min(score, 100)


def extract_count(text, patterns):
    """
    Extrait un nombre associé à un libellé précis.
    Exemples : 1500 participants, 1,5k gagnants.
    """
    for pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)

        if not match:
            continue

        raw = match.group(1).lower()
        raw = raw.replace(" ", "").replace("\u00a0", "")

        try:
            if raw.endswith("k"):
                value = float(raw[:-1].replace(",", ".")) * 1000
            else:
                value = float(raw.replace(",", "."))

            return int(value)

        except ValueError:
            continue

    return None


def extract_statistics(text):
    comments = extract_count(text, [
        r"([\d\s.,]+k?)\s*commentaires?",
        r"([\d\s.,]+k?)\s*comments?"
    ])

    winners = extract_count(text, [
        r"([\d\s.,]+k?)\s*gagnants?",
        r"([\d\s.,]+k?)\s*winners?",
        r"([\d\s.,]+k?)\s*personnes\s+gagnantes"
    ])

    # On cherche un nombre de participants explicitement annoncé.
    # Les commentaires ne sont jamais utilisés comme substitut.
    participants = extract_count(text, [
        r"([\d\s.,]+k?)\s*participants?",
        r"([\d\s.,]+k?)\s*participant·e?s?",
        r"([\d\s.,]+k?)\s*entrants?"
    ])

    return comments, winners, participants


def competition_analysis(participants, winners):
    """
    Calcule une probabilité indicative uniquement si la source
    annonce explicitement participants et gagnants.
    """

    result = {
        "competition_level": "Inconnue",
        "theoretical_probability": None,
        "competition_score": None,
        "statistics_reliable": False,
        "chance_priority": "Inconnue"
    }

    if (
        participants is None
        or winners is None
        or participants <= 0
        or winners <= 0
        or winners > participants
    ):
        return result

    probability = (winners / participants) * 100

    if probability > 5:
        priority = "Priorité 1"
        level = "Faible"

    elif probability >= 1:
        priority = "Priorité 2"
        level = "Modérée"

    else:
        priority = "Sous les seuils"
        level = "Élevée"

    result.update({
        "competition_level": level,
        "theoretical_probability": round(probability, 2),
        "competition_score": round(probability, 2),
        "statistics_reliable": True,
        "chance_priority": priority
    })

    return result


def extract_prize_value(text):
    """Repère les valeurs de lots en euros annoncées explicitement."""
    values = []
    patterns = [
        r"(?:valeur|d'une valeur|d’une valeur|pour une valeur de|estimé à|estimée à)\s*(?:de)?\s*([\d\s.,]+)\s*(?:€|euros?)",
        r"(?:bon d'achat|bon cadeau|carte cadeau|chèque cadeau|lot|cadeau|à gagner|a gagner)\s*[^€\n]{0,60}?([\d\s.,]+)\s*(?:€|euros?)"
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text or "", re.IGNORECASE):
            raw = match.group(1).replace(" ", "").replace("\u00a0", "")
            if "," in raw:
                raw = raw.replace(".", "").replace(",", ".")
            elif re.search(r"\.\d{3}$", raw):
                raw = raw.replace(".", "")
            try:
                value = float(raw)
                if 1 <= value <= 100000:
                    values.append(value)
            except ValueError:
                pass
    return max(values) if values else None


def extract_location_candidates(text):
    """Extrait quelques noms de lieux explicitement introduits dans le texte."""
    pattern = (
        r"\b(?:à|a|près de|proche de|situé à|située à|basé à|basée à|"
        r"se trouve à|dans la commune de|dans la ville de)\s+"
        r"([A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’.-]*(?:\s+[A-ZÀ-ÖØ-Þ][\wÀ-ÿ'’.-]*){0,3})"
    )
    candidates = []
    for match in re.finditer(pattern, text or ""):
        place = match.group(1).strip(" .,;:!?")
        if place and place.lower() not in ("france", "instagram", "facebook"):
            if place not in candidates:
                candidates.append(place)
    return candidates[:3]


def geocode_place(place):
    """Géocode une commune française avec Nominatim, puis met le résultat en cache."""
    if place in GEO_CACHE:
        return GEO_CACHE[place]

    params = urllib.parse.urlencode({
        "q": place + ", France",
        "format": "jsonv2",
        "limit": 1,
        "countrycodes": "fr"
    })
    url = "https://nominatim.openstreetmap.org/search?" + params
    try:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "AventHunter2026/4.0 (contest location matching)"}
        )
        with urllib.request.urlopen(request, timeout=12) as response:
            data = json.loads(response.read().decode("utf-8"))
        if data:
            result = (float(data[0]["lat"]), float(data[0]["lon"]))
        else:
            result = None
    except Exception as error:
        print(f"[GEO] Géocodage impossible pour {place}: {error}")
        result = None

    GEO_CACHE[place] = result
    time.sleep(1.1)  # Respecte la politique d'utilisation du service public Nominatim.
    return result


def distance_km(point_a, point_b):
    from math import radians, sin, cos, sqrt, atan2
    lat1, lon1 = point_a
    lat2, lon2 = point_b
    dlat = radians(lat2 - lat1)
    dlon = radians(lon2 - lon1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlon / 2) ** 2
    return 6371 * 2 * atan2(sqrt(a), sqrt(1 - a))


def find_local_match(text, config):
    """Repère d'abord les villes-centres, puis géocode les communes citées."""
    lower = (text or "").lower()
    radius = float(config.get("local_radius_km", 50))

    for city in LOCAL_CENTERS:
        if re.search(r"(?<!\w)" + re.escape(city.lower()) + r"(?!\w)", lower):
            return {
                "place": city,
                "reference_city": city,
                "distance_km": 0.0
            }

    best = None
    for place in extract_location_candidates(text):
        if place.lower() in {"gagner", "remporter", "participer", "découvrir", "tenter"}:
            continue
        point = geocode_place(place)
        if not point:
            continue
        nearest_city, nearest_distance = min(
            ((city, distance_km(point, coords)) for city, coords in LOCAL_CENTERS.items()),
            key=lambda item: item[1]
        )
        if nearest_distance <= radius and (best is None or nearest_distance < best["distance_km"]):
            best = {
                "place": place,
                "reference_city": nearest_city,
                "distance_km": round(nearest_distance, 1)
            }
    return best


def contextual_bonus(text, config):
    """
    Bonus de pertinence géographique et thématique.
    Ne mesure jamais les chances de gagner ni le nombre de participants.
    """
    lower = (text or "").lower()
    local_business = any(word in lower for word in LOCAL_BUSINESS_KEYWORDS)
    coffee_specialist = any(word in lower for word in COFFEE_KEYWORDS)
    gift_card = any(word in lower for word in GIFT_CARD_KEYWORDS)

    prize_value = extract_prize_value(text)
    local_match = find_local_match(text, config) if local_business else None
    minimum_prize = float(config.get("minimum_local_prize_eur", 50))
    local_eligible = bool(
        local_match
        and prize_value is not None
        and prize_value >= minimum_prize
    )

    details = {
        "local_city": LOCAL_BONUSES["local_city"] if local_eligible else 0,
        "local_business": LOCAL_BONUSES["local_business"] if local_eligible else 0,
        "coffee_specialist": LOCAL_BONUSES["coffee_specialist"] if coffee_specialist else 0,
        "gift_card": LOCAL_BONUSES["gift_card"] if gift_card else 0
    }
    metadata = {
        "local_eligible": local_eligible,
        "local_place": local_match["place"] if local_match else None,
        "local_reference_city": local_match["reference_city"] if local_match else None,
        "local_distance_km": local_match["distance_km"] if local_match else None,
        "prize_value_eur": prize_value
    }

    return details, sum(details.values()), metadata


def interest_score(base, comments=None, winners=None, bonus=0):
    """
    Le score d'intérêt est indépendant de la probabilité de gagner.
    """
    return min(100, max(0, int(base or 0) + int(bonus or 0)))


def assign_priority(contest):
    score = contest.get("interest_score", 0) or 0
    probability = contest.get("theoretical_probability_percent")
    reliable = contest.get("statistics_reliable", False)

    if score < MIN_INTEREST_SCORE:
        return "Score insuffisant", 3

    if not reliable or probability is None:
        return "Inconnue", 4

    if probability > 5:
        return "Priorité 1", 1

    if probability >= 1:
        return "Priorité 2", 2

    return "Sous les seuils", 3


def parse_feed(content, source, config=None):
    config = config or {}
    root = ET.fromstring(content)

    entries = root.findall(".//item")

    if not entries:
        entries = root.findall(
            ".//{http://www.w3.org/2005/Atom}entry"
        )

    results = []

    for item in entries:

        def get(tag):
            node = item.find(tag)

            if node is None:
                node = item.find(
                    "{http://www.w3.org/2005/Atom}" + tag
                )

            return (
                (node.text or "").strip()
                if node is not None
                else ""
            )

        title = get("title")
        link = get("link")

        if not link:
            node = item.find(
                "{http://www.w3.org/2005/Atom}link"
            )

            if node is not None:
                link = node.attrib.get("href", "")

        description = get("description") or get("summary")

        if not title or not link:
            continue

        description = unescape(
            re.sub(r"<[^>]+>", " ", description)
        )

        text = title + " " + description
        instagram_post, instagram_profile = extract_instagram_links(link + " " + description)

        comments, winners, participants = extract_statistics(text)

        analysis = competition_analysis(participants, winners)

        base = basic_score(text)
        bonus_details, bonus_total, local_metadata = contextual_bonus(text, config)
        score = interest_score(base, comments, winners, bonus_total)

        contest = {
            "id": hashlib.sha256(
                link.encode()
            ).hexdigest()[:16],

            "title": title,
            "url": link,
            "description": description[:1000],
            "source": source,
            "instagram_url": instagram_post,
            "instagram_profile_url": instagram_profile,

            "category": classify(text),

            "score": base,
            "interest_score": score,
            "context_bonus": bonus_total,
            "context_bonus_details": bonus_details,
            **local_metadata,

            "comments_count": comments,
            "winners_count": winners,
            "participants_count": participants,

            "competition_level": analysis["competition_level"],

            "theoretical_probability_percent":
                analysis["theoretical_probability"],

            "competition_score":
                analysis["competition_score"],

            "statistics_reliable":
                analysis["statistics_reliable"],

            "chance_priority":
                analysis["chance_priority"],

            "status": "À vérifier",

            "found_at": datetime.now(
                timezone.utc
            ).isoformat()
        }

        priority, rank = assign_priority(contest)

        contest["priority"] = priority
        contest["priority_rank"] = rank

        results.append(contest)

    return results




def scrape_jcg_pages(config):
    """Importe les concours publics listés par JeuxConcoursGratuits.fr."""
    pages = config.get("aggregator_pages", [])
    results = []
    for page_url in pages:
        try:
            html = fetch(page_url).decode("utf-8", errors="replace")
            matches = list(re.finditer(
                r'''href=["']([^"']*/concours/[^"']+)["']''',
                html,
                re.IGNORECASE
            ))
            previous_end = 0
            for match in matches:
                href = unescape(match.group(1))
                if href.startswith("/"):
                    link = urllib.parse.urljoin(page_url, href)
                else:
                    link = href
                if not link.startswith("https://jeuxconcoursgratuits.fr/concours/"):
                    continue

                raw_context = html[max(previous_end, match.start() - 1800):match.start()]
                previous_end = match.end()
                clean = unescape(re.sub(r"<[^>]+>", " ", raw_context))
                clean = re.sub(r"\s+", " ", clean).strip()
                clean = clean[-900:]
                slug = urllib.parse.urlparse(link).path.rstrip("/").split("/")[-1]
                title = re.sub(r"-[a-z0-9]{3,}$", "", slug)
                title = title.replace("-", " ").strip().capitalize()
                if not title:
                    title = "Jeu concours importé de JCG"

                item = {
                    "title": title[:240],
                    "link": link,
                    "description": clean
                }
                results.append(item)
        except Exception as error:
            print(f"[JCG] Échec {page_url}: {error}")
        time.sleep(1)

    # Convertit les résultats dans le même format que les flux RSS.
    if not results:
        return []
    root = ET.Element("rss")
    channel = ET.SubElement(root, "channel")
    for result in results:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = result["title"]
        ET.SubElement(node, "link").text = result["link"]
        ET.SubElement(node, "description").text = result["description"]
    parsed = parse_feed(ET.tostring(root, encoding="utf-8"), "JeuxConcoursGratuits", config)

    # La fiche JCG contient le lien vers la publication Instagram d'origine.
    # On enrichit un lot limité à chaque passage pour ne pas surcharger le site.
    for contest in parsed[:40]:
        post_url, profile_url = enrich_instagram_link(contest["url"])
        contest["instagram_url"] = post_url
        contest["instagram_profile_url"] = profile_url
        if not post_url and not profile_url:
            print(f"[INSTAGRAM] Aucun lien direct trouvé : {contest['title']}")
        time.sleep(0.35)

    return parsed


def main():
    config = load_json(CONFIG_FILE, {})

    DATA_DIR.mkdir(exist_ok=True)

    global GEO_CACHE
    GEO_CACHE = load_json(GEOCACHE_FILE, {})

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
    reddit_queries = config.get("reddit_queries", [])

    found = 0

    for query in queries:
        feeds = []

        if sources.get("google_news", True):
            feeds.append(("Google News", google_url(query)))

        if sources.get("bing_news", True):
            feeds.append(("Bing News", bing_url(query)))

        if sources.get("reddit", True) and query in reddit_queries:
            feeds.append(("Reddit", reddit_url(query)))

        for source, url in feeds:
            try:
                content = fetch(url)

                for item in parse_feed(content, source, config):
                    if item["url"] not in by_url:
                        by_url[item["url"]] = item
                        found += 1

            except Exception as error:
                print(f"[ERREUR] {source} / {query}: {error}")

    for item in scrape_jcg_pages(config):
        if item["url"] not in by_url:
            by_url[item["url"]] = item
            found += 1
        else:
            # Complète les anciennes fiches quand le lien Instagram devient disponible.
            for field in ("instagram_url", "instagram_profile_url"):
                if item.get(field):
                    by_url[item["url"]][field] = item[field]

    results = list(by_url.values())

    # Mise à jour des informations de tous les concours,
    # y compris ceux déjà enregistrés.
    for item in results:

        comments = item.get("comments_count")
        winners = item.get("winners_count")
        participants = item.get("participants_count")

        analysis = competition_analysis(participants, winners)

        base = item.get("score", 0) or 0
        text = (item.get("title", "") + " " + item.get("description", ""))
        bonus_details, bonus_total, local_metadata = contextual_bonus(text, config)

        item["context_bonus"] = bonus_total
        item["context_bonus_details"] = bonus_details
        item.update(local_metadata)
        item["interest_score"] = interest_score(
            base, comments, winners, bonus_total
        )

        item["competition_level"] = analysis["competition_level"]

        item["theoretical_probability_percent"] = (
            analysis["theoretical_probability"]
        )

        item["competition_score"] = analysis["competition_score"]

        item["statistics_reliable"] = analysis["statistics_reliable"]

        item["chance_priority"] = analysis["chance_priority"]

        priority, rank = assign_priority(item)

        item["priority"] = priority
        item["priority_rank"] = rank

    # Les meilleures chances fiables passent en premier,
    # puis les concours dont les chances sont inconnues.
    results.sort(
        key=lambda item: (
            item.get("priority_rank", 4),
            -(item.get("interest_score", 0) or 0)
        )
    )

    maximum = int(config.get("max_results", 5000))
    results = results[:maximum]

    GEOCACHE_FILE.write_text(json.dumps(GEO_CACHE, ensure_ascii=False, indent=2), encoding="utf-8")

    OUTPUT_FILE.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(f"Analyse terminée : {found} nouveaux résultats.")
    print(f"Total enregistré : {len(results)}")

    print(
        "Priorité 1 :",
        sum(1 for x in results if x.get("priority") == "Priorité 1")
    )

    print(
        "Priorité 2 :",
        sum(1 for x in results if x.get("priority") == "Priorité 2")
    )

    print(
        "Probabilité inconnue :",
        sum(1 for x in results if x.get("priority") == "Inconnue")
    )


if __name__ == "__main__":
    main()

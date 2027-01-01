#!/usr/bin/env python3
"""Matfotch collector — pulls open concours from the official portal.

Source: https://www.emploi-public.ma/fr/concours-liste (paginated).
Runs daily on GitHub Actions (see .github/workflows/collect.yml) and can
run anywhere with internet:  python3 collect.py [--pages 12]

Output: concours.json next to this file — only offers whose deadline is
today or later, deduplicated, sorted by deadline. If the source is
unreachable, the existing concours.json is left untouched and the script
exits non-zero, so stale-but-real data is never replaced by emptiness.
"""
import json
import re
import sys
import urllib.request
from datetime import date, datetime
from html import unescape
from pathlib import Path

BASE = Path(__file__).resolve().parent
OUT = BASE / "concours.json"
LIST_URL = "https://www.emploi-public.ma/fr/concours-liste"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml", "Accept-Language": "fr-FR,fr;q=0.9"}

MONTHS = {"janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5,
          "juin": 6, "juillet": 7, "août": 8, "aout": 8, "septembre": 9,
          "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12}


def fetch(url, tries=4):
    import time
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            last = e
            print(f"fetch attempt {attempt + 1} failed: {e}")
            time.sleep(10 * (attempt + 1))
    raise last


def text_lines(html_doc):
    doc = re.sub(r"(?is)<(script|style).*?</\1>", " ", html_doc)
    doc = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr|article|section)>", "\n", doc)
    doc = re.sub(r"<[^>]+>", " ", doc)
    lines = [re.sub(r"\s+", " ", unescape(l)).strip() for l in doc.splitlines()]
    return [l for l in lines if l]


def parse_fr_date(s):
    m = re.search(r"(\d{1,2})\s+([A-Za-zéûôà]+)\s+(\d{4})", s)
    if not m:
        return None
    month = MONTHS.get(m.group(2).lower())
    if not month:
        return None
    return date(int(m.group(3)), month, int(m.group(1)))


def diploma_level(title):
    t = title.lower()
    if "architecte" in t:
        return "master", "Diplôme d'architecte ou équivalent"
    if "inspecteur des finances" in t or "cadre de catégorie a" in t:
        return "master", "Master ou équivalent (échelle 11)"
    if "adjoint administratif" in t:
        return "bac", "Bac ou équivalent"
    if "ingénieur" in t or "ingenieur" in t:
        return "ingenieur", "Ingénieur d'État ou équivalent"
    if any(k in t for k in ("médecin", "medecin", "pharmacien", "chirurgien", "vétérinaire")):
        return "doctorat", "Doctorat en médecine/pharmacie ou équivalent"
    if "maître de conférences" in t or "maitre de conférences" in t or "professeur de l'enseignement supérieur" in t:
        return "doctorat", "Doctorat"
    if "administrateur 2" in t or "administrateur de 2" in t or "deuxième grade" in t and "administrateur" in t:
        return "master", "Master ou équivalent (échelle 11)"
    if "secondaire qualifié" in t or "agrégé" in t:
        return "master", "Master ou équivalent"
    if "technicien de 3" in t or "technicien 3" in t:
        return "technicien", "Technicien spécialisé (Bac+2) ou équivalent"
    if "technicien de 4" in t or "technicien 4" in t or "adjoint technique" in t:
        return "bac", "Technicien (Bac) ou équivalent"
    if "infirmier" in t or "sage-femme" in t or "technicien de santé" in t:
        return "licence", "Licence en sciences infirmières/techniques de santé"
    if any(k in t for k in ("administrateur", "attaché", "professeur", "inspecteur", "conseiller")):
        return "licence", "Licence ou équivalent"
    return "licence", "Voir les conditions dans l'avis officiel"


def parse_page(html_doc, today):
    """Parse one list page into offer dicts (facts only; summaries are ours)."""
    lines = text_lines(html_doc)
    offers = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.lower().startswith("avis de concours") or line.lower().startswith("avis de recrutement"):
            title = re.sub(r"^Avis de (concours|recrutement) de recrutement de\s+", "", line, flags=re.I)
            title = re.sub(r"^Avis de (concours|recrutement) de\s+", "", title, flags=re.I).strip()
            block = lines[i + 1:i + 9]
            admin = block[0] if block else ""
            posts, deadline, exam = None, None, None
            for b in block:
                m = re.search(r"(\d[\d\s.]*)\s*postes?\b", b)
                if m and posts is None:
                    posts = int(re.sub(r"[^\d]", "", m.group(1)) or 0)
                if "limite de dépôt" in b.lower() or "limite de depot" in b.lower():
                    deadline = parse_fr_date(b)
                if "date du concours" in b.lower():
                    exam = parse_fr_date(b)
            if deadline and deadline >= today:
                level, label = diploma_level(title)
                offers.append({
                    "id": re.sub(r"[^a-z0-9]+", "-", (admin + " " + title).lower()).strip("-")[:90],
                    "title": f"{admin} — {title}" if admin else title,
                    "administration": admin,
                    "posts": posts or 0,
                    "diploma_level": level,
                    "diploma_label": label,
                    "specialties": [],
                    "city": "",
                    "region": "",
                    "national": True,
                    "deadline": f"{deadline.isoformat()}T16:30:00+01:00",
                    "exam_date": exam.isoformat() if exam else "",
                    "official_url": LIST_URL,
                    "source_note": "Collecté automatiquement depuis emploi-public.ma; vérifier l'avis officiel.",
                })
        i += 1
    return offers


def collect(pages=12, today=None):
    today = today or date.today()
    found = {}
    for page in range(1, pages + 1):
        url = LIST_URL if page == 1 else f"{LIST_URL}?page={page}"
        offers = parse_page(fetch(url), today)
        new = [o for o in offers if o["id"] not in found]
        for o in new:
            found[o["id"]] = o
        print(f"page {page}: {len(offers)} open offers, {len(new)} new (total {len(found)})")
        if page > 2 and not new:
            break
    return sorted(found.values(), key=lambda o: o["deadline"])


if __name__ == "__main__":
    pages = 12
    if "--pages" in sys.argv:
        pages = int(sys.argv[sys.argv.index("--pages") + 1])
    try:
        offers = collect(pages)
    except Exception as e:
        print(f"COLLECTION FAILED ({e}); keeping existing concours.json", file=sys.stderr)
        sys.exit(1)
    if not offers:
        print("No open offers collected; keeping existing concours.json", file=sys.stderr)
        sys.exit(1)
    OUT.write_text(json.dumps(offers, ensure_ascii=False, indent=1), encoding="utf-8")
    total = sum(o["posts"] for o in offers)
    print(f"Wrote {len(offers)} open concours ({total} postes) to {OUT.name} at {datetime.now().isoformat(timespec='seconds')}")

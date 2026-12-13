"""Vérification des mises à jour (releases GitHub) et déclenchement via Watchtower."""
from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

DEPOT = os.environ.get("GITHUB_REPO", "jgondellier/pea-tracker")
WATCHTOWER_URL = os.environ.get("WATCHTOWER_URL", "http://watchtower:8080/v1/update")


def version_locale() -> str:
    v = os.environ.get("APP_VERSION", "").strip()
    if v:
        return v.lstrip("v")
    f = Path(__file__).resolve().parent.parent / "VERSION"
    return f.read_text().strip() if f.exists() else "dev"


def _tuple(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) or (0,)


def derniere_release(timeout: float = 5) -> dict | None:
    """Dernière release publiée sur GitHub : {'version', 'notes', 'url', 'date'} ou None."""
    req = urllib.request.Request(f"https://api.github.com/repos/{DEPOT}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "pea-tracker"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.load(r)
    except Exception:
        return None
    return {"version": d.get("tag_name", "").lstrip("v"), "notes": d.get("body") or "",
            "url": d.get("html_url"), "date": (d.get("published_at") or "")[:10]}


def mise_a_jour_disponible(locale: str, distante: str) -> bool:
    if locale == "dev" or not distante:
        return False
    return _tuple(distante) > _tuple(locale)


def watchtower_configure() -> bool:
    return bool(os.environ.get("WATCHTOWER_HTTP_API_TOKEN"))


def lancer_watchtower(timeout: float = 120) -> str:
    """Demande à Watchtower de télécharger la nouvelle image et de redémarrer les conteneurs."""
    token = os.environ.get("WATCHTOWER_HTTP_API_TOKEN", "")
    req = urllib.request.Request(WATCHTOWER_URL, method="POST", headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return f"Watchtower a répondu {r.status}. L'appli redémarre si une nouvelle image a été trouvée."

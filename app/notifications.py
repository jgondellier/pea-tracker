"""Notifications sur le téléphone via Home Assistant.

Méthode recommandée : un WEBHOOK dédié (rapport.env)
  HA_WEBHOOK_URL  ex. http://192.168.1.20:8123/api/webhook/pea-xxxxxxxx
  Le webhook ne peut déclencher qu'une automatisation, qui envoie la notification : aucun jeton
  Home Assistant n'est stocké sur le NAS. Voir docs/home-assistant-webhook.yaml.

Méthode de secours : l'API avec un jeton (déconseillée : un jeton HA donne TOUS les droits)
  HA_URL, HA_TOKEN, HA_SERVICE (script.notifier par défaut ou notify.xxx), HA_CIBLE (parents).
"""
from __future__ import annotations

import json
import os
import urllib.request

NIVEAUX = {"VENDRE": "important", "ALLÉGER": "info", "RENFORCER": "info", "IMPORT": "info", "ERREUR": "important"}


def mode() -> str:
    if os.environ.get("HA_WEBHOOK_URL", "").strip():
        return "webhook"
    if os.environ.get("HA_URL", "").strip() and os.environ.get("HA_TOKEN", "").strip():
        return "jeton"
    return "aucun"


def configure() -> bool:
    return mode() != "aucun"


def _service() -> tuple[str, str]:
    s = os.environ.get("HA_SERVICE", "script.notifier").strip() or "script.notifier"
    domaine, _, nom = s.partition(".")
    return domaine, nom


def charge(titre: str, message: str, niveau: str = "info", tag: str = "") -> tuple[str, dict]:
    """Chemin d'API et contenu JSON à envoyer, selon le type de service."""
    domaine, nom = _service()
    if domaine == "script":
        corps = {"titre": titre, "message": message, "niveau": niveau,
                 "cible": os.environ.get("HA_CIBLE", "parents")}
        if tag:
            corps["tag"] = tag
    else:
        corps = {"title": titre, "message": message}
        if tag:
            corps["data"] = {"tag": tag}
    return f"/api/services/{domaine}/{nom}", corps


def envoyer(titre: str, message: str, niveau: str = "info", tag: str = "", timeout: float = 10) -> None:
    m = mode()
    if m == "aucun":
        raise RuntimeError("Home Assistant non configuré (HA_WEBHOOK_URL).")
    if m == "webhook":
        corps = {"titre": titre, "message": message, "niveau": niveau, "tag": tag,
                 "cible": os.environ.get("HA_CIBLE", "parents")}
        req = urllib.request.Request(os.environ["HA_WEBHOOK_URL"].strip(), data=json.dumps(corps).encode(),
                                     method="POST", headers={"Content-Type": "application/json"})
    else:
        chemin, corps = charge(titre, message, niveau, tag)
        req = urllib.request.Request(
            os.environ["HA_URL"].rstrip("/") + chemin, data=json.dumps(corps).encode(), method="POST",
            headers={"Authorization": f"Bearer {os.environ['HA_TOKEN'].strip()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        if r.status >= 300:
            raise RuntimeError(f"Home Assistant a répondu {r.status}")


def alertes_signaux(positions, precedents: dict) -> list[dict]:
    """Une alerte par ligne dont le signal vient de passer à VENDRE, ALLÉGER ou RENFORCER."""
    out = []
    for _, r in positions.iterrows():
        avant, maintenant = precedents.get(r["Ticker"]), r["Signal"]
        if maintenant == "CONSERVER" or maintenant == avant:
            continue
        raison = r["_raisons"][0] if r["_raisons"] else ""
        out.append({
            "ticker": r["Ticker"],
            "titre": f"PEA · {maintenant} {r['Ligne']}",
            "message": f"{r['Cours']:.2f} €".replace(".", ",")
                       + f" ({r['Perf nette %']:+.1f} % net vs PRU). ".replace(".", ",", 1) + raison,
            "niveau": NIVEAUX.get(maintenant, "info"),
            "tag": f"pea-{r['Ticker']}",
        })
    return out

"""Répartition du portefeuille par type, secteur et zone, et mesures de concentration.

Secteur et pays des actions viennent de Yahoo Finance (mis en cache dans data/metadonnees.json) ;
les ETF sont classés par zone d'après leur nom. Tout est modifiable dans l'appli (onglet Analyse),
les corrections étant gardées dans config.yaml.
"""
from __future__ import annotations

import json

import pandas as pd

import data

FICHIER = data.DATA_DIR / "metadonnees.json"

SECTEURS = {
    "Financial Services": "Finance", "Industrials": "Industrie", "Utilities": "Services aux collectivités",
    "Consumer Defensive": "Consommation de base", "Consumer Cyclical": "Consommation cyclique",
    "Technology": "Technologie", "Healthcare": "Santé", "Energy": "Énergie", "Basic Materials": "Matériaux",
    "Communication Services": "Communication", "Real Estate": "Immobilier",
}
PAYS = {"France": "France", "Netherlands": "Pays-Bas", "Germany": "Allemagne", "Belgium": "Belgique",
        "Italy": "Italie", "Spain": "Espagne", "Luxembourg": "Luxembourg", "Ireland": "Irlande",
        "United States": "États-Unis", "Switzerland": "Suisse", "United Kingdom": "Royaume-Uni"}
ZONES_ETF = [  # (mots dans le nom, zone)
    (["world", "monde", "msci acwi", "all country"], "Monde"),
    (["s&p 500", "s p 500", "nasdaq", "usa", "us "], "États-Unis"),
    (["emerg", "emerging"], "Pays émergents"),
    (["europe", "stoxx", "euro "], "Europe"),
    (["cac", "france"], "France"),
    (["japan", "japon", "topix"], "Japon"),
]


def zone_etf(nom: str) -> str:
    n = " " + str(nom).lower() + " "
    for mots, z in ZONES_ETF:
        if any(m in n for m in mots):
            return z
    return "Autre"


def est_etf(ticker: str, nom: str, quote_type: str | None = None) -> bool:
    if quote_type:
        return quote_type.upper() == "ETF"
    n = str(nom).lower()
    return any(m in n for m in ("etf", "ucits", "tracker", "amundi pea", "ishares", "lyxor"))


def charger_cache() -> dict:
    try:
        return json.loads(FICHIER.read_text())
    except Exception:
        return {}


def completer(tickers: dict[str, str], cache: dict, interroger=None) -> dict:
    """Ajoute au cache les valeurs inconnues. `tickers` : ticker → nom. `interroger(ticker)` renvoie
    le dictionnaire info de Yahoo (yfinance) ; None pour ne pas interroger le réseau."""
    nouveau = dict(cache)
    for t, nom in tickers.items():
        if t in nouveau:
            continue
        info = {}
        if interroger:
            try:
                info = interroger(t) or {}
            except Exception:
                info = {}
        etf = est_etf(t, nom or info.get("longName", ""), info.get("quoteType"))
        nouveau[t] = {
            "type": "ETF" if etf else "Action",
            "secteur": "Diversifié (ETF)" if etf else SECTEURS.get(info.get("sector"), info.get("sector") or "Inconnu"),
            "zone": zone_etf(nom or info.get("longName", "")) if etf
            else PAYS.get(info.get("country"), info.get("country") or ("France" if t.endswith(".PA") else "Inconnu")),
        }
    return nouveau


def sauver_cache(cache: dict) -> None:
    FICHIER.parent.mkdir(parents=True, exist_ok=True)
    FICHIER.write_text(json.dumps(cache, ensure_ascii=False, indent=1))


def info_yahoo(ticker: str) -> dict:
    import yfinance as yf

    return yf.Ticker(ticker).info


def tableau(positions: pd.DataFrame, meta: dict, corrections: dict | None = None) -> pd.DataFrame:
    corrections = corrections or {}
    rows = []
    for _, r in positions.iterrows():
        m = meta.get(r["Ticker"], {}) | corrections.get(r["Ticker"], {})
        rows.append({"Ligne": r["Ligne"], "Ticker": r["Ticker"], "Valeur": r["Valeur"],
                     "Type": m.get("type", "Action"), "Secteur": m.get("secteur", "Inconnu"),
                     "Zone": m.get("zone", "Inconnu")})
    t = pd.DataFrame(rows)
    if not t.empty:
        t["Poids %"] = t["Valeur"] / t["Valeur"].sum() * 100
    return t


def concentration(t: pd.DataFrame) -> list[str]:
    """Constats simples sur la concentration du portefeuille."""
    if t.empty:
        return []
    out = []
    top = t.sort_values("Poids %", ascending=False).iloc[0]
    if top["Poids %"] > 25:
        out.append(f"⚠️ {top['Ligne']} pèse {top['Poids %']:.0f} % du portefeuille : une baisse de 20 % de "
                   f"cette seule valeur coûterait {top['Poids %'] * 0.2:.1f} % au total.".replace(".", ","))
    actions = t[t["Type"] == "Action"]
    if not actions.empty:
        fr = actions[actions["Zone"] == "France"]["Poids %"].sum()
        if fr > 40:
            out.append(f"🇫🇷 Les actions françaises font {fr:.0f} % du portefeuille, bien plus que le poids de "
                       "la France dans un indice mondial. Tes ETF Monde rééquilibrent en partie cette exposition.")
        secteurs = actions.groupby("Secteur")["Poids %"].sum().sort_values(ascending=False)
        if len(secteurs) and secteurs.iloc[0] > 30:
            out.append(f"🏦 Le secteur {secteurs.index[0]} représente {secteurs.iloc[0]:.0f} % du portefeuille.")
    etf = t[t["Type"] == "ETF"]["Poids %"].sum()
    out.append(f"📊 {etf:.0f} % en ETF, {100 - etf:.0f} % en actions détenues en direct, "
               f"{len(t)} lignes.")
    return out

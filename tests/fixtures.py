"""Données simulées partagées par les tests (aucun accès réseau)."""
import numpy as np
import pandas as pd

import signals


def faux_historique(ticker: str, periode: str = "2y", debut=None, fin="2026-12-11", n=900) -> pd.DataFrame:
    graine = sum(map(ord, ticker))
    rng = np.random.default_rng(graine)
    idx = pd.bdate_range(end=fin, periods=n)
    base = 50 + graine % 150
    close = base * np.exp(np.cumsum(rng.normal(0.0003, 0.014, n)))
    return signals.indicateurs(pd.DataFrame({"Close": close}, index=idx))


def operations_demo() -> pd.DataFrame:
    return pd.DataFrame([
        {"date": "2024-02-01", "type": "VERSEMENT", "montant": 15000},
        {"date": "2024-02-05", "type": "ACHAT", "ticker": "TTE.PA", "nom": "TotalEnergies", "quantite": 30, "prix": 60, "courtage": 4.90, "ttf": 5.40},
        {"date": "2024-03-12", "type": "ACHAT", "ticker": "AI.PA", "nom": "Air Liquide", "quantite": 12, "prix": 170, "courtage": 4.90, "ttf": 6.12},
        {"date": "2024-04-20", "type": "ACHAT", "ticker": "CW8.PA", "nom": "Amundi MSCI World", "quantite": 6, "prix": 470, "courtage": 4.90, "ttf": 0},
        {"date": "2024-06-14", "type": "ACHAT", "ticker": "SU.PA", "nom": "Schneider Electric", "quantite": 10, "prix": 215, "courtage": 4.90, "ttf": 6.45},
        {"date": "2024-06-28", "type": "DIVIDENDE", "ticker": "TTE.PA", "montant": 23.7},
        {"date": "2024-11-04", "type": "VENTE", "ticker": "SU.PA", "quantite": 10, "prix": 238, "courtage": 4.90},
        {"date": "2025-01-15", "type": "ACHAT", "ticker": "TTE.PA", "quantite": 10, "prix": 55, "courtage": 2.75, "ttf": 2.20},
        {"date": "2025-05-20", "type": "DIVIDENDE", "ticker": "AI.PA", "montant": 39.6},
        {"date": "2025-09-10", "type": "VENTE", "ticker": "AI.PA", "quantite": 4, "prix": 158, "courtage": 3.16},
        {"date": "2026-03-02", "type": "ACHAT", "ticker": "MC.PA", "nom": "LVMH", "quantite": 3, "prix": 600, "courtage": 4.90, "ttf": 7.20},
        {"date": "2026-06-30", "type": "DIVIDENDE", "ticker": "TTE.PA", "montant": 31.2},
    ])

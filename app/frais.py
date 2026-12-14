"""Estimation des frais d'un ordre sur PEA chez Fortuneo (Euronext Paris, Bruxelles, Amsterdam).

Les montants réels figurent sur l'avis d'opéré : saisis-les quand tu les as.
L'estimation sert à pré-remplir la saisie et à simuler un achat ou une vente.

Grille Fortuneo (fortuneo.fr/bourse, consultée en décembre 2026) :
  Starter    : 0 € pour le 1er ordre du mois ≤ 500 €, sinon 0,35 %
  Progress   : 4,90 € jusqu'à 3 000 €, puis 0,15 %
  Trader Pro : 9,50 € jusqu'à 10 000 €, puis 0,10 %
Plafond légal PEA pour un ordre passé en ligne : 0,5 % du montant.
TTF : 0,4 % des achats d'actions françaises de capitalisation > 1 Md€ (0,3 % avant le 1er avril 2025),
      pas sur les ventes ni sur les ETF.
"""
from __future__ import annotations

import pandas as pd

PLAFOND_PEA = 0.005
FORMULES = ["Starter", "Progress", "Trader Pro", "Personnalisée"]


def courtage(montant: float, cfg: dict, premier_ordre_du_mois: bool = False) -> float:
    if montant <= 0:
        return 0.0
    f = cfg.get("formule", "Progress")
    if f == "Starter":
        c = 0.0 if (premier_ordre_du_mois and montant <= 500) else montant * 0.0035
    elif f == "Progress":
        c = 4.90 if montant <= 3000 else montant * 0.0015
    elif f == "Trader Pro":
        c = 9.50 if montant <= 10000 else montant * 0.0010
    else:
        c = cfg.get("frais_fixe", 0.0) + montant * cfg.get("frais_pct", 0.0) / 100
    return round(min(c, montant * PLAFOND_PEA), 2)


def taux_ttf(date: pd.Timestamp | None = None) -> float:
    if date is not None and pd.Timestamp(date) < pd.Timestamp("2025-04-01"):
        return 0.003
    return 0.004


def ttf(montant: float, ticker: str, cfg: dict, date=None) -> float:
    return round(montant * taux_ttf(date), 2) if ticker in cfg.get("ttf_tickers", []) else 0.0


def premier_ordre_du_mois(ops: pd.DataFrame, date) -> bool:
    if ops is None or ops.empty:
        return True
    d = pd.to_datetime(ops["date"], errors="coerce")
    jour = pd.Timestamp(date)
    meme_mois = (d.dt.year == jour.year) & (d.dt.month == jour.month) & ops["type"].isin(["ACHAT", "VENTE"])
    return not meme_mois.any()


def estimer(sens: str, quantite: float, prix: float, ticker: str, cfg: dict,
            date=None, ops: pd.DataFrame | None = None) -> dict:
    montant = quantite * prix
    premier = premier_ordre_du_mois(ops, date or pd.Timestamp.today())
    c = courtage(montant, cfg, premier)
    t = ttf(montant, ticker, cfg, date) if sens == "ACHAT" else 0.0
    return {"montant": montant, "courtage": c, "ttf": t, "total": c + t}


def seuil_rentabilite(quantite: float, cout_total: float, cfg: dict) -> float:
    """Cours de vente minimal pour récupérer le coût total (frais d'achat inclus) après frais de vente."""
    if quantite <= 0:
        return 0.0
    bas, haut = cout_total / quantite, cout_total / quantite * 1.1 + 20 / quantite
    for _ in range(60):
        mil = (bas + haut) / 2
        net = quantite * mil - courtage(quantite * mil, cfg)
        bas, haut = (mil, haut) if net < cout_total else (bas, mil)
    return haut


def simuler_renfort(montant_cible: float, prix: float, quantite: float, cout_total: float,
                    ticker: str, cfg: dict) -> dict | None:
    """Effet d'un achat d'environ `montant_cible` € sur le PRU."""
    q = int(montant_cible // prix)
    if q < 1:
        return None
    e = estimer("ACHAT", q, prix, ticker, cfg)
    nouveau_pru = (cout_total + q * prix + e["total"]) / (quantite + q)
    return {"quantite": q, **e, "nouveau_pru": nouveau_pru}


# ------------------------------------------------------------------ avant de passer un ordre
def _fr(x: float, decimales: int = 2) -> str:
    return f"{x:,.{decimales}f}".replace(",", " ").replace(".", ",")

def mois_suivant(date) -> pd.Timestamp:
    d = pd.Timestamp(date)
    return (d + pd.offsets.MonthBegin(1)).normalize()


def preparer_ordre(sens: str, montant: float, ticker: str, soumis_ttf: bool, cfg: dict,
                   date=None, ops: pd.DataFrame | None = None) -> dict:
    """Coût d'un ordre d'environ `montant` €, coût aller-retour et conseils pour payer moins."""
    date = pd.Timestamp(date or pd.Timestamp.today()).normalize()
    premier = premier_ordre_du_mois(ops, date)
    c = courtage(montant, cfg, premier)
    t = round(montant * taux_ttf(date), 2) if (sens == "ACHAT" and soumis_ttf) else 0.0
    vente = courtage(montant, cfg)      # revente future du même montant (hors ordre gratuit)
    aller_retour = c + t + vente if sens == "ACHAT" else c
    res = {"montant": montant, "courtage": c, "ttf": t, "total": c + t,
           "pct": (c + t) / montant * 100 if montant else 0.0,
           "vente_estimee": vente, "aller_retour": aller_retour,
           "hausse_necessaire": aller_retour / montant * 100 if montant else 0.0,
           "premier_du_mois": premier, "conseils": []}
    k = res["conseils"]
    f = cfg.get("formule", "Progress")

    if f == "Starter":
        if premier and montant <= 500:
            k.append("✅ Ordre gratuit : c'est ton premier ordre du mois et il ne dépasse pas 500 €.")
        elif premier and montant <= 600:
            k.append(f"💡 En ramenant l'ordre à 500 €, il serait gratuit (1er ordre du mois) : "
                     f"{_fr(c, 2)} € économisés.")
        elif not premier and montant <= 500:
            k.append(f"💡 Ton ordre gratuit du mois est déjà utilisé. Le même ordre passé à partir du "
                     f"{mois_suivant(date):%d/%m} serait gratuit : {_fr(c, 2)} € économisés.")
    elif f == "Progress" and montant < 980:
        k.append(f"⚠️ En Progress, un ordre de {_fr(montant, 0)} € paie {_fr(c, 2)} € ({_fr(c / montant * 100, 2)} %). "
                 "Les petits ordres reviennent cher : regrouper plusieurs achats réduit le pourcentage.")
    elif f == "Trader Pro" and montant < 1900:
        k.append(f"⚠️ En Trader Pro, {_fr(c, 2)} € pour {_fr(montant, 0)} € ({_fr(c / montant * 100, 2)} %) : "
                 "cette formule est faite pour des ordres plus gros.")
    if t:
        k.append(f"ℹ️ La TTF ({_fr(t, 2)} €, 0,4 %) pèse {'plus' if t > c else 'moins'} que le courtage. Elle "
                 "s'applique aux actions françaises de plus d'1 Md€, pas aux ETF ni aux sociétés étrangères.")
    if sens == "ACHAT" and montant:
        k.append(f"📈 Pour être rentable après la revente, le cours doit monter d'au moins "
                 f"{_fr(res['hausse_necessaire'], 2)} % (frais d'achat + vente estimée).")
    return res


def comparer_formules(ops: pd.DataFrame, depuis=None) -> pd.DataFrame:
    """Courtage qu'auraient coûté tes ordres passés avec chaque formule (TTF exclue : identique partout)."""
    if ops is None or ops.empty:
        return pd.DataFrame()
    o = ops[ops["type"].isin(["ACHAT", "VENTE"])].copy()
    o["date"] = pd.to_datetime(o["date"])
    if depuis is not None:
        o = o[o["date"] >= pd.Timestamp(depuis)]
    if o.empty:
        return pd.DataFrame()
    o = o.sort_values("date", kind="stable")
    o["montant"] = o["quantite"].astype(float) * o["prix"].astype(float)
    rows = []
    for f in ["Starter", "Progress", "Trader Pro"]:
        total, mois_utilises = 0.0, set()
        for _, r in o.iterrows():
            m = (r["date"].year, r["date"].month)
            total += courtage(r["montant"], {"formule": f}, m not in mois_utilises)
            mois_utilises.add(m)
        rows.append({"Formule": f, "Courtage": round(total, 2)})
    out = pd.DataFrame(rows)
    out["Ordres"] = len(o)
    out["Payé réellement"] = round(float(o["courtage"].astype(float).sum()), 2)
    return out.sort_values("Courtage").reset_index(drop=True)

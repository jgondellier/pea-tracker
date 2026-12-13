"""Journal des opérations : positions, PRU, plus-values réalisées, frais, espèces.

Méthode du coût moyen pondéré (PMP), celle utilisée par les courtiers français :
  - à l'achat, le coût (cours × quantité + courtage + TTF) s'ajoute au stock ;
  - à la vente, on sort une fraction du coût proportionnelle à la quantité vendue.
La plus-value nette d'une vente = produit de la vente − courtage de vente − coût sorti (frais d'achat inclus).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

TYPES = ["ACHAT", "VENTE", "DIVIDENDE", "FRAIS", "VERSEMENT", "RETRAIT"]
COLONNES = ["date", "type", "ticker", "nom", "quantite", "prix", "courtage", "ttf", "montant", "note"]


@dataclass
class Position:
    ticker: str
    nom: str = ""
    quantite: float = 0.0
    cout_titres: float = 0.0      # cours × quantité, hors frais
    frais_achat: float = 0.0      # courtage + TTF payés à l'achat, encore attachés aux titres détenus
    date_debut: pd.Timestamp | None = None   # 1er achat de la détention en cours

    @property
    def cout_total(self) -> float:
        return self.cout_titres + self.frais_achat

    @property
    def pru(self) -> float:
        return self.cout_total / self.quantite if self.quantite else 0.0

    @property
    def pru_hors_frais(self) -> float:
        return self.cout_titres / self.quantite if self.quantite else 0.0


@dataclass
class Journal:
    positions: dict[str, Position] = field(default_factory=dict)
    ventes: list[dict] = field(default_factory=list)        # une ligne par vente, détaillée
    flux: list[dict] = field(default_factory=list)          # tous les mouvements, pour les cumuls par date
    etats: list[dict] = field(default_factory=list)         # état de chaque ligne après chaque opération
    erreurs: list[str] = field(default_factory=list)
    a_des_versements: bool = False

    # ---------- vues
    def positions_ouvertes(self) -> list[Position]:
        return [p for p in self.positions.values() if p.quantite > 1e-9]

    def flux_df(self) -> pd.DataFrame:
        cols = ["date", "ticker", "categorie", "montant"]
        return pd.DataFrame(self.flux, columns=cols)

    def ventes_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.ventes)

    def etats_df(self) -> pd.DataFrame:
        return pd.DataFrame(self.etats, columns=["date", "ticker", "quantite", "cout_total"])

    def total(self, categorie: str) -> float:
        return sum(f["montant"] for f in self.flux if f["categorie"] == categorie)

    @property
    def especes(self) -> float:
        """Solde espèces théorique (n'a de sens que si les versements sont saisis)."""
        return sum(f["montant"] for f in self.flux if f["categorie"] in
                   ("versement", "retrait", "achat_titres", "courtage_achat", "ttf",
                    "vente_titres", "courtage_vente", "dividende", "autres_frais"))


def _num(x) -> float:
    try:
        v = float(str(x).replace(",", ".").replace(" ", "")) if x is not None and str(x).strip() != "" else 0.0
        return 0.0 if pd.isna(v) else v
    except ValueError:
        return 0.0


def lire_dates(serie: pd.Series) -> pd.Series:
    """Accepte 2025-06-01 (ISO) comme 01/06/2025 (format français), mélangés."""
    if pd.api.types.is_datetime64_any_dtype(serie):
        return serie
    txt = serie.astype(str).str.strip()
    iso = txt.str.match(r"^\d{4}-\d{2}-\d{2}")
    out = pd.to_datetime(txt.where(iso).str[:10], errors="coerce", format="%Y-%m-%d")
    fr = pd.to_datetime(txt.where(~iso), errors="coerce", dayfirst=True, format="mixed")
    return out.fillna(fr)


def normaliser(ops: pd.DataFrame) -> pd.DataFrame:
    """Nettoie un tableau d'opérations (saisie, import CSV) et le trie par date."""
    df = ops.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    for c in COLONNES:
        if c not in df.columns:
            df[c] = None
    df = df[COLONNES]
    df["type"] = df["type"].astype(str).str.strip().str.upper()
    df = df[df["type"].isin(TYPES)]
    df["date"] = lire_dates(df["date"])
    df = df.dropna(subset=["date"])
    df["ticker"] = df["ticker"].fillna("").astype(str).str.strip().str.upper()
    df["nom"] = df["nom"].fillna("").astype(str).str.strip()
    df["note"] = df["note"].fillna("").astype(str)
    for c in ("quantite", "prix", "courtage", "ttf", "montant"):
        df[c] = df[c].map(_num)
    return df.sort_values("date", kind="stable").reset_index(drop=True)


def calculer(ops: pd.DataFrame) -> Journal:
    j = Journal()
    for i, op in normaliser(ops).iterrows():
        d, t, tk = op["date"], op["type"], op["ticker"]
        flux = lambda cat, m, tk=tk: j.flux.append({"date": d, "ticker": tk, "categorie": cat, "montant": m})  # noqa: E731

        if t in ("ACHAT", "VENTE", "DIVIDENDE") and not tk:
            j.erreurs.append(f"Ligne {i + 1} ({t} du {d:%d/%m/%Y}) : ticker manquant, ignorée.")
            continue
        pos = j.positions.setdefault(tk, Position(tk)) if tk else None
        if pos is not None and op["nom"]:
            pos.nom = op["nom"]

        if t == "ACHAT":
            q, p = op["quantite"], op["prix"]
            if q <= 0 or p <= 0:
                j.erreurs.append(f"Ligne {i + 1} : achat {tk} du {d:%d/%m/%Y} sans quantité ou prix, ignoré.")
                continue
            if pos.quantite <= 1e-9:
                pos.date_debut = d
            pos.quantite += q
            pos.cout_titres += q * p
            pos.frais_achat += op["courtage"] + op["ttf"]
            flux("achat_titres", -q * p)
            flux("courtage_achat", -op["courtage"])
            flux("ttf", -op["ttf"])

        elif t == "VENTE":
            q, p = op["quantite"], op["prix"]
            if q <= 0 or p <= 0:
                j.erreurs.append(f"Ligne {i + 1} : vente {tk} du {d:%d/%m/%Y} sans quantité ou prix, ignorée.")
                continue
            if q > pos.quantite + 1e-9:
                j.erreurs.append(
                    f"Ligne {i + 1} : vente de {q:g} {tk} le {d:%d/%m/%Y} alors que seulement "
                    f"{pos.quantite:g} détenus ; quantité ramenée à {pos.quantite:g}.")
                q = pos.quantite
                if q <= 0:
                    continue
            ratio = q / pos.quantite
            cout_sorti, frais_sortis = pos.cout_titres * ratio, pos.frais_achat * ratio
            produit = q * p
            frais_vente = op["courtage"]
            pv_brute = produit - cout_sorti
            pv_nette = pv_brute - frais_sortis - frais_vente
            j.ventes.append({
                "Date": d, "Ticker": tk, "Nom": pos.nom or tk, "Quantité": q, "Prix de vente": p,
                "PRU (frais inclus)": (cout_sorti + frais_sortis) / q, "Produit brut": produit,
                "Coût d'achat (hors frais)": cout_sorti, "Frais d'achat imputés": frais_sortis,
                "Frais de vente": frais_vente, "Plus-value brute": pv_brute, "Plus-value nette": pv_nette,
                "Perf. nette %": pv_nette / (cout_sorti + frais_sortis) * 100,
                "Durée de détention (j)": (d - pos.date_debut).days if pos.date_debut is not None else None,
            })
            pos.quantite -= q
            pos.cout_titres -= cout_sorti
            pos.frais_achat -= frais_sortis
            if pos.quantite <= 1e-9:
                pos.quantite = pos.cout_titres = pos.frais_achat = 0.0
                pos.date_debut = None
            flux("vente_titres", produit)
            flux("courtage_vente", -frais_vente)
            flux("pv_realisee_nette", pv_nette)

        elif t == "DIVIDENDE":
            flux("dividende", op["montant"])
        elif t == "FRAIS":
            flux("autres_frais", -abs(op["montant"]))
        elif t == "VERSEMENT":
            j.a_des_versements = True
            flux("versement", op["montant"])
        elif t == "RETRAIT":
            flux("retrait", -abs(op["montant"]))

        if pos is not None and t in ("ACHAT", "VENTE"):
            j.etats.append({"date": d, "ticker": tk, "quantite": pos.quantite, "cout_total": pos.cout_total})
    return j


def depuis_portefeuille(pf: pd.DataFrame) -> pd.DataFrame:
    """Convertit l'ancien portefeuille.csv (quantité + PRU) en opérations d'achat de reprise."""
    rows = []
    for _, l in pf.iterrows():
        rows.append({
            "date": l["date_achat"] if pd.notna(l.get("date_achat")) else pd.Timestamp("2020-01-01"),
            "type": "ACHAT", "ticker": l["ticker"], "nom": l.get("nom") or "",
            "quantite": l["quantite"], "prix": l["pru"], "courtage": 0.0, "ttf": 0.0, "montant": 0.0,
            "note": "Reprise : PRU frais inclus (détail des frais inconnu)",
        })
    return pd.DataFrame(rows, columns=COLONNES)

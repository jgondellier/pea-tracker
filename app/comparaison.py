"""Comparaison avec un ETF de référence et rendement annualisé (TRI).

Principe : chaque euro que tu as mis dans un achat (frais compris) est placé le même jour dans
l'ETF de référence, frais de courtage estimés déduits ; chaque euro que tu as récupéré par une
vente est retiré de l'ETF le même jour. Les deux portefeuilles reçoivent et rendent donc
exactement le même argent aux mêmes dates : seul le choix des titres diffère.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

import frais
import journal

REFERENCES = {
    "DCAM.PA": "Amundi PEA Monde (MSCI World)",
    "WPEA.PA": "iShares MSCI World Swap PEA",
    "CW8.PA": "Amundi MSCI World",
    "PSP5.PA": "Amundi PEA S&P 500",
    "CAC.PA": "Amundi CAC 40",
}


def tri(flux: list[tuple[pd.Timestamp, float]]) -> float | None:
    """Taux de rendement interne annualisé (XIRR). Dépôts négatifs, retraits et valeur finale positifs."""
    flux = [(pd.Timestamp(d), m) for d, m in flux if abs(m) > 1e-9]
    if not flux or all(m >= 0 for _, m in flux) or all(m <= 0 for _, m in flux):
        return None
    t0 = min(d for d, _ in flux)
    ans = [((d - t0).days / 365.25, m) for d, m in flux]

    def van(r):
        return sum(m / (1 + r) ** t for t, m in ans)

    bas, haut = -0.9999, 1000.0
    if van(bas) * van(haut) > 0:
        return None
    for _ in range(200):
        mil = (bas + haut) / 2
        if van(bas) * van(mil) <= 0:
            haut = mil
        else:
            bas = mil
    return (bas + haut) / 2


@dataclass
class Comparaison:
    reference: str
    serie: pd.DataFrame                      # gain cumulé : toi vs référence
    tri_toi: float | None
    tri_ref: float | None
    gain_toi: float
    gain_ref: float
    investi: float
    duree_jours: int
    alertes: list[str] = field(default_factory=list)
    par_ligne: pd.DataFrame = field(default_factory=pd.DataFrame)


def _mouvements(jr: journal.Journal) -> pd.DataFrame:
    """Par date et par ligne : argent sorti pour acheter (frais inclus) et argent récupéré des ventes."""
    fx = jr.flux_df()
    if fx.empty:
        return pd.DataFrame(columns=["date", "ticker", "investi", "recupere"])
    fx["investi"] = -fx["montant"].where(fx["categorie"].isin(["achat_titres", "courtage_achat", "ttf"]), 0.0)
    fx["recupere"] = fx["montant"].where(fx["categorie"].isin(["vente_titres", "courtage_vente"]), 0.0)
    return fx.groupby(["date", "ticker"], as_index=False)[["investi", "recupere"]].sum()


def _simuler(mvts: pd.DataFrame, prix: pd.Series, cfg: dict, jours: pd.DatetimeIndex):
    """Rejoue les mouvements dans l'ETF de référence. Retourne (valeur/jour, investi cumulé, récupéré cumulé, flux)."""
    prix = prix.reindex(prix.index.union(jours)).ffill().bfill()
    parts, flux = 0.0, []
    evenements = mvts.groupby("date")[["investi", "recupere"]].sum().sort_index()
    parts_j = pd.Series(0.0, index=jours)
    investi_j = pd.Series(0.0, index=jours)
    recup_j = pd.Series(0.0, index=jours)
    investi = recup = 0.0
    for d, e in evenements.iterrows():
        p = float(prix.loc[:d].iloc[-1]) if not prix.loc[:d].empty else float(prix.iloc[0])
        if e["investi"] > 0:
            c = frais.courtage(e["investi"], cfg)
            parts += (e["investi"] - c) / p
            investi += e["investi"]
            flux.append((d, -e["investi"]))
        if e["recupere"] > 0:
            # retirer le même montant net ; si l'ETF ne vaut pas assez, on vend tout
            brut_necessaire = e["recupere"] + frais.courtage(e["recupere"], cfg)
            brut = min(brut_necessaire, parts * p)
            obtenu = brut - frais.courtage(brut, cfg)
            parts -= brut / p
            recup += obtenu
            flux.append((d, obtenu))
        parts_j.loc[parts_j.index >= d] = parts
        investi_j.loc[investi_j.index >= d] = investi
        recup_j.loc[recup_j.index >= d] = recup
    valeur = parts_j * prix.reindex(jours)
    return valeur, investi_j, recup_j, flux, parts * float(prix.reindex(jours).iloc[-1])


def comparer(an, prix_reference: pd.Series, reference: str, cfg: dict) -> Comparaison | None:
    """`an` : résultat de analyse.analyser. `prix_reference` : clôtures de l'ETF de référence."""
    jr, serie = an.journal, an.serie
    mvts = _mouvements(jr)
    mvts = mvts[(mvts["investi"] > 0) | (mvts["recupere"] > 0)]
    if mvts.empty or serie.empty:
        return None
    jours = serie.index
    alertes = []
    if prix_reference.index[0] > mvts["date"].min():
        alertes.append(f"L'historique de {reference} commence le {prix_reference.index[0]:%d/%m/%Y}, après ton "
                       "premier achat : les achats antérieurs sont simulés au premier cours connu.")
    valeur_ref, investi_j, recup_j, flux_ref, valeur_finale_ref = _simuler(mvts, prix_reference, cfg, jours)

    # Gain cumulé de la référence, comparable à celui du portefeuille (latent avant frais de vente)
    gain_ref_j = valeur_ref + recup_j - investi_j
    df = pd.DataFrame({"Mon portefeuille": serie["Gain cumulé"], REFERENCES.get(reference, reference): gain_ref_j})

    # TRI : mêmes conventions des deux côtés (valeur finale nette des frais de vente estimés)
    fx = jr.flux_df()
    flux_toi = [(r["date"], -r["investi"]) for _, r in mvts.iterrows() if r["investi"] > 0]
    flux_toi += [(r["date"], r["recupere"]) for _, r in mvts.iterrows() if r["recupere"] > 0]
    flux_toi += [(r["date"], r["montant"]) for _, r in fx[fx["categorie"].isin(["dividende", "autres_frais"])].iterrows()]
    fin = jours[-1]
    valeur_toi = an.resume["valeur_titres"] - an.resume["frais_vente_estimes"]
    flux_toi.append((fin, valeur_toi))
    valeur_ref_nette = valeur_finale_ref - frais.courtage(valeur_finale_ref, cfg)
    flux_ref = flux_ref + [(fin, valeur_ref_nette)]

    investi = float(mvts["investi"].sum())
    gain_toi = an.resume["gain_total_net"]
    gain_ref = valeur_ref_nette + float(recup_j.iloc[-1]) - float(investi_j.iloc[-1])
    duree = (fin - mvts["date"].min()).days
    if duree < 365:
        alertes.append(f"Période de {duree} jours : un rendement annualisé sur moins d'un an amplifie les écarts.")

    return Comparaison(reference, df, tri(flux_toi), tri(flux_ref), gain_toi, gain_ref, investi, duree, alertes,
                       _par_ligne(an, mvts, prix_reference, cfg))


def _par_ligne(an, mvts: pd.DataFrame, prix_ref: pd.Series, cfg: dict) -> pd.DataFrame:
    """Pour chaque ligne : ce qu'elle a rapporté vs le même argent placé dans la référence."""
    pl = an.par_ligne
    if pl.empty:
        return pd.DataFrame()
    fin = an.serie.index[-1]
    rows = []
    for tk, g in mvts.groupby("ticker"):
        _, _, recup_j, _, valeur_fin = _simuler(g, prix_ref, cfg, pd.bdate_range(g["date"].min(), fin))
        ref = valeur_fin - frais.courtage(valeur_fin, cfg) + float(recup_j.iloc[-1]) - float(g["investi"].sum())
        ligne = pl[pl["Ticker"] == tk]
        if ligne.empty:
            continue
        toi = float(ligne["Gain total net"].iloc[0])
        rows.append({"Ligne": ligne["Ligne"].iloc[0], "Ticker": tk, "Investi": float(g["investi"].sum()),
                     "Gain de la ligne": toi, "Même argent dans la référence": ref, "Écart": toi - ref})
    out = pd.DataFrame(rows)
    return out.sort_values("Écart", ascending=False) if not out.empty else out

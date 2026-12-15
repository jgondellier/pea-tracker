"""Calcul partagé par l'interface et le rapport mail : positions, signaux, gains, frais, historique."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import pandas as pd

import data
import frais
import journal
import signals

Histo = Callable[[str, str, "pd.Timestamp | None"], pd.DataFrame]


@dataclass
class Analyse:
    positions: pd.DataFrame                     # lignes détenues, une par ticker
    journal: journal.Journal
    erreurs: list[str]
    historiques: dict[str, pd.DataFrame]
    resume: dict = field(default_factory=dict)
    par_ligne: pd.DataFrame = field(default_factory=pd.DataFrame)
    par_annee: pd.DataFrame = field(default_factory=pd.DataFrame)
    serie: pd.DataFrame = field(default_factory=pd.DataFrame)   # valeur, coût, gain cumulé par jour


def tendance(prix: float, moy: dict[str, float], sma200: float) -> str:
    """Tendance court terme (moyenne 1 sem. vs 1 mois) et de fond (cours vs moyenne 200 j)."""
    ecart = moy["1 sem."] / moy["1 mois"] - 1
    court = "↗" if ecart > 0.01 else "↘" if ecart < -0.01 else "→"
    if pd.isna(sma200):
        return f"{court} court terme"
    fond = "↗" if prix >= sma200 else "↘"
    return f"{court} court · {fond} fond"


def _histo_defaut(ticker: str, periode: str, debut=None) -> pd.DataFrame:
    return signals.indicateurs(data.historique(ticker, periode, debut))


def analyser(ops: pd.DataFrame, cfg: dict, histo: Histo | None = None) -> Analyse:
    histo = histo or _histo_defaut
    jr = journal.calculer(ops)
    erreurs = list(jr.erreurs)
    historiques: dict[str, pd.DataFrame] = {}
    debut_ops = jr.etats[0]["date"] if jr.etats else None

    # Cours de toutes les lignes achetées un jour (y compris soldées, pour l'historique)
    for tk in jr.positions:
        try:
            historiques[tk] = histo(tk, cfg["historique"], debut_ops)
        except Exception as e:  # ticker inconnu, réseau…
            erreurs.append(f"{tk} : cours indisponibles ({e})")

    # ------------------------------------------------ lignes détenues
    lignes = []
    for pos in jr.positions_ouvertes():
        h = historiques.get(pos.ticker)
        if h is None:
            continue
        prix = float(h["Close"].iloc[-1])
        veille = float(h["Close"].iloc[-2]) if len(h) > 1 else prix
        valeur = pos.quantite * prix
        frais_vente = frais.courtage(valeur, cfg)
        pv_nette = valeur - frais_vente - pos.cout_total
        perf_nette = pv_nette / pos.cout_total * 100 if pos.cout_total else 0.0
        sig = signals.evaluer(h, pos.pru, pos.date_debut, cfg, perf_nette)
        raisons = list(sig.raisons)
        if sig.action in ("VENDRE", "ALLÉGER"):
            raisons.append(f"Tout vendre maintenant : {pv_nette:+,.2f} € net (frais de vente estimés {frais_vente:.2f} €)"
                           .replace(",", " "))
        if sig.action == "RENFORCER":
            sim = frais.simuler_renfort(cfg["montant_renfort"], prix, pos.quantite, pos.cout_total, pos.ticker, cfg)
            if sim:
                raisons.append(
                    f"Renfort simulé : {sim['quantite']} titres ≈ {sim['montant']:.0f} €, frais ≈ {sim['total']:.2f} € "
                    f"(courtage {sim['courtage']:.2f} + TTF {sim['ttf']:.2f}) → PRU {pos.pru:.2f} → {sim['nouveau_pru']:.2f} €")
        moy = signals.moyennes(h)
        lignes.append({
            "Ligne": pos.nom or pos.ticker, "Ticker": pos.ticker, "Qté": pos.quantite,
            "PRU": pos.pru, "PRU hors frais": pos.pru_hors_frais, "Cours": prix,
            "Jour %": (prix / veille - 1) * 100,
            **{f"Moy. {k}": v for k, v in moy.items()},
            # mêmes valeurs que la règle du signal (NaN si l'historique ne couvre pas la période)
            "Moy. 6 mois": float(h["MOY_6M"].iloc[-1]), "Moy. 12 mois": float(h["MOY_12M"].iloc[-1]),
            "Valeur": valeur, "Coût total": pos.cout_total, "Frais d'achat": pos.frais_achat,
            "Frais de vente estimés": frais_vente, "+/- value nette": pv_nette, "Perf nette %": perf_nette,
            "Perf %": (prix / pos.pru - 1) * 100,
            "Seuil de rentabilité": frais.seuil_rentabilite(pos.quantite, pos.cout_total, cfg),
            "Tendance": tendance(prix, moy, float(h["SMA200"].iloc[-1])),
            "Signal": sig.action, "Score": sig.score, "_raisons": raisons, "_date": h.index[-1],
            "_debut": pos.date_debut,
        })
    res = pd.DataFrame(lignes)

    # ------------------------------------------------ résumé
    t = jr.total
    valeur = float(res["Valeur"].sum()) if not res.empty else 0.0
    resume = {
        "valeur_titres": valeur,
        "cout_detenu": float(res["Coût total"].sum()) if not res.empty else 0.0,
        "frais_vente_estimes": float(res["Frais de vente estimés"].sum()) if not res.empty else 0.0,
        "latent_net": float(res["+/- value nette"].sum()) if not res.empty else 0.0,
        "realise_net": t("pv_realisee_nette"),
        "dividendes": t("dividende"),
        "courtage_achat": -t("courtage_achat"),
        "courtage_vente": -t("courtage_vente"),
        "ttf": -t("ttf"),
        "autres_frais": -t("autres_frais"),
        "a_des_versements": jr.a_des_versements,
        "capital_apporte": t("versement") + t("retrait"),
        "especes": jr.especes,
    }
    resume["frais_payes"] = resume["courtage_achat"] + resume["courtage_vente"] + resume["ttf"] + resume["autres_frais"]
    resume["gain_total_net"] = resume["realise_net"] + resume["dividendes"] - resume["autres_frais"] + resume["latent_net"]
    if not res.empty:
        jour = (res["Valeur"] - res["Valeur"] / (1 + res["Jour %"] / 100)).sum()
        resume["jour_eur"] = float(jour)
        resume["jour_pct"] = float(jour / (valeur - jour) * 100) if valeur != jour else 0.0

    an = Analyse(res, jr, erreurs, historiques, resume)
    an.par_ligne = _par_ligne(jr, res)
    an.serie = _serie(jr, historiques)
    an.par_annee = _par_annee(jr, an.serie)
    return an


def _par_ligne(jr: journal.Journal, res: pd.DataFrame) -> pd.DataFrame:
    fx = jr.flux_df()
    if fx.empty:
        return pd.DataFrame()
    piv = fx.pivot_table(index="ticker", columns="categorie", values="montant", aggfunc="sum", fill_value=0.0)
    for c in ("achat_titres", "courtage_achat", "ttf", "courtage_vente", "pv_realisee_nette", "dividende", "vente_titres"):
        if c not in piv:
            piv[c] = 0.0
    lat = res.set_index("Ticker")["+/- value nette"] if not res.empty else pd.Series(dtype=float)
    rows = []
    for tk, r in piv.iterrows():
        if not tk or tk not in jr.positions:
            continue
        pos = jr.positions[tk]
        latent = float(lat.get(tk, 0.0))
        rows.append({
            "Ligne": pos.nom or tk, "Ticker": tk, "Statut": "Détenue" if pos.quantite > 0 else "Soldée",
            "Total acheté": -r["achat_titres"], "Total vendu": r["vente_titres"],
            "Courtage": -(r["courtage_achat"] + r["courtage_vente"]), "TTF": -r["ttf"],
            "Plus-value réalisée nette": r["pv_realisee_nette"], "Dividendes": r["dividende"],
            "Latente nette": latent,
            "Gain total net": r["pv_realisee_nette"] + r["dividende"] + latent,
        })
    out = pd.DataFrame(rows)
    if not out.empty:
        num = out.select_dtypes("number").columns
        out[num] = out[num] + 0.0   # supprime les « -0,00 »
    return out.sort_values("Gain total net", ascending=False) if not out.empty else out


def _serie(jr: journal.Journal, historiques: dict[str, pd.DataFrame]) -> pd.DataFrame:
    et = jr.etats_df()
    if et.empty:
        return pd.DataFrame()
    debut = et["date"].min()
    fin = max([h.index[-1] for h in historiques.values()], default=pd.Timestamp.today().normalize())
    jours = pd.bdate_range(debut, fin)
    valeur = pd.Series(0.0, index=jours)
    cout = pd.Series(0.0, index=jours)
    for tk, g in et.groupby("ticker"):
        g = g.groupby("date").last()
        q = g["quantite"].reindex(jours.union(g.index)).ffill().fillna(0).reindex(jours)
        c = g["cout_total"].reindex(jours.union(g.index)).ffill().fillna(0).reindex(jours)
        cout += c
        if tk in historiques:
            px = historiques[tk]["Close"].reindex(jours.union(historiques[tk].index)).ffill().reindex(jours)
            # sans cours (avant cotation, ticker inconnu) : on valorise au coût
            valeur += np.where(px.isna(), c, q * px.fillna(0))
        else:
            valeur += c
    fx = jr.flux_df()

    def cumul(cats):
        s = fx[fx["categorie"].isin(cats)].groupby("date")["montant"].sum()
        return s.reindex(jours.union(s.index), fill_value=0).cumsum().reindex(jours).ffill().fillna(0)

    df = pd.DataFrame({"Valeur des titres": valeur, "Coût des titres détenus": cout})
    df["Plus-values réalisées nettes"] = cumul(["pv_realisee_nette"])
    df["Dividendes"] = cumul(["dividende"])
    df["Autres frais"] = cumul(["autres_frais"])
    df["Frais payés"] = -cumul(["courtage_achat", "courtage_vente", "ttf", "autres_frais"])
    df["Latent (avant frais de vente)"] = df["Valeur des titres"] - df["Coût des titres détenus"]
    df["Gain cumulé"] = (df["Plus-values réalisées nettes"] + df["Dividendes"] + df["Autres frais"]
                         + df["Latent (avant frais de vente)"])
    return df


def _par_annee(jr: journal.Journal, serie: pd.DataFrame) -> pd.DataFrame:
    fx = jr.flux_df()
    if fx.empty:
        return pd.DataFrame()
    fx["Année"] = fx["date"].dt.year
    piv = fx.pivot_table(index="Année", columns="categorie", values="montant", aggfunc="sum", fill_value=0.0)
    for c in ("achat_titres", "vente_titres", "courtage_achat", "courtage_vente", "ttf", "autres_frais",
              "pv_realisee_nette", "dividende", "versement", "retrait"):
        if c not in piv:
            piv[c] = 0.0
    out = pd.DataFrame({
        "Achats": -piv["achat_titres"], "Ventes": piv["vente_titres"],
        "Plus-values réalisées nettes": piv["pv_realisee_nette"], "Dividendes": piv["dividende"],
        "Courtage": -(piv["courtage_achat"] + piv["courtage_vente"]), "TTF": -piv["ttf"],
        "Autres frais": -piv["autres_frais"], "Versements nets": piv["versement"] + piv["retrait"],
    })
    if not serie.empty:
        fin_annee = serie["Gain cumulé"].groupby(serie.index.year).last()
        out = out.reindex(out.index.union(fin_annee.index), fill_value=0.0)
        out["Gain de l'année (réalisé + latent)"] = fin_annee.diff().fillna(fin_annee).reindex(out.index).fillna(0.0)
    out = out + 0.0   # supprime les « -0,00 »
    out.index.name = "Année"
    return out.sort_index(ascending=False)

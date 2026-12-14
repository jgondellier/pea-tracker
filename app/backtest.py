"""Test des signaux sur l'historique : « si j'avais suivi les règles à la lettre, aurais-je fait mieux ? »

Pour chaque ligne, deux stratégies partent du même achat (même date, même montant) :
  - Conserver : on achète et on ne touche plus à rien ;
  - Suivre les signaux, évalués chaque jour avec les seules données connues ce jour-là :
      VENDRE    → tout vendre ;
      ALLÉGER   → vendre la moitié (une seule fois par position) ;
      RENFORCER → racheter le montant de l'achat initial (au plus 3 fois, 20 séances d'écart) ;
      après une vente totale, rachat avec l'argent récupéré quand la tendance redevient
      haussière (cours > moyenne 50 j > moyenne 200 j).
Les frais (courtage selon ta formule, TTF à l'achat) sont déduits à chaque ordre.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import comparaison
import frais
import signals

ECART_RENFORTS = 20
MAX_RENFORTS = 3


@dataclass
class Resultat:
    ticker: str
    debut: pd.Timestamp
    fin: pd.Timestamp
    investi: float                 # argent apporté (achat initial + renforts)
    final: float                   # valeur finale nette des frais de vente + espèces
    frais: float
    ordres: int
    tri: float | None
    journal: list[dict] = field(default_factory=list)

    @property
    def gain(self) -> float:
        return self.final - self.investi


def _acheter(montant: float, prix: float, ticker: str, cfg: dict) -> tuple[int, float]:
    q = int(montant // prix)
    if q < 1:
        return 0, 0.0
    e = frais.estimer("ACHAT", q, prix, ticker, cfg)
    return q, e["total"]


def conserver(h: pd.DataFrame, debut: pd.Timestamp, montant: float, ticker: str, cfg: dict) -> Resultat | None:
    v = h[h.index >= debut]
    if len(v) < 2:
        return None
    p0, p1 = float(v["Close"].iloc[0]), float(v["Close"].iloc[-1])
    q, f = _acheter(montant, p0, ticker, cfg)
    if not q:
        return None
    investi = q * p0 + f
    fv = frais.courtage(q * p1, cfg)
    final = q * p1 - fv
    return Resultat(ticker, v.index[0], v.index[-1], investi, final, f + fv, 1,
                    comparaison.tri([(v.index[0], -investi), (v.index[-1], final)]))


def suivre(h: pd.DataFrame, debut: pd.Timestamp, montant: float, ticker: str, cfg: dict) -> Resultat | None:
    """`h` doit contenir les indicateurs (signals.indicateurs) et l'historique antérieur à `debut`."""
    positions = np.flatnonzero(h.index >= debut)
    if len(positions) < 2:
        return None
    i0 = positions[0]
    close = h["Close"].to_numpy()
    sma50, sma200 = h["SMA50"].to_numpy(), h["SMA200"].to_numpy()

    q, f = _acheter(montant, close[i0], ticker, cfg)
    if not q:
        return None
    cout = q * close[i0] + f
    especes, investi, frais_tot, ordres = 0.0, cout, f, 1
    entree, allege, renforts, dernier_renfort = h.index[i0], False, 0, i0
    i_entree = i0
    flux = [(h.index[i0], -cout)]
    jrn = [{"Date": h.index[i0], "Ordre": "Achat", "Quantité": q, "Cours": close[i0], "Frais": f, "Raison": "achat initial"}]

    for i in positions[1:]:
        p, d = close[i], h.index[i]
        if q > 0:
            # seule la période depuis l'entrée compte (plus haut, croisements récents) : fenêtre réduite
            sig = signals.evaluer(h.iloc[min(i_entree, i - 6): i + 1], cout / q, entree, cfg)
            vendre = 0
            if sig.action == "VENDRE":
                vendre = q
            elif sig.action == "ALLÉGER" and not allege and q >= 2:
                vendre, allege = q // 2, True
            if vendre:
                fv = frais.courtage(vendre * p, cfg)
                especes += vendre * p - fv
                cout *= (q - vendre) / q
                q -= vendre
                frais_tot += fv
                ordres += 1
                jrn.append({"Date": d, "Ordre": "Vente", "Quantité": vendre, "Cours": p, "Frais": fv,
                            "Raison": f"{sig.action} (score {sig.score:+d}) : " + " ; ".join(sig.raisons[:3])})
                if q == 0:
                    allege, renforts = False, 0
                continue
            if (sig.action == "RENFORCER" and renforts < MAX_RENFORTS and i - dernier_renfort >= ECART_RENFORTS):
                qa, fa = _acheter(montant, p, ticker, cfg)
                if qa:
                    q += qa
                    cout += qa * p + fa
                    investi += qa * p + fa
                    frais_tot += fa
                    ordres += 1
                    renforts, dernier_renfort = renforts + 1, i
                    flux.append((d, -(qa * p + fa)))
                    jrn.append({"Date": d, "Ordre": "Renfort", "Quantité": qa, "Cours": p, "Frais": fa,
                                "Raison": "signal RENFORCER"})
        elif not np.isnan(sma200[i]) and p > sma50[i] > sma200[i] and especes > p:
            qa, fa = _acheter(especes - 10, p, ticker, cfg)   # 10 € gardés pour couvrir les frais
            if qa:
                q, cout = qa, qa * p + fa
                especes -= cout
                frais_tot += fa
                ordres += 1
                entree, dernier_renfort, i_entree = d, i, i
                jrn.append({"Date": d, "Ordre": "Rachat", "Quantité": qa, "Cours": p, "Frais": fa,
                            "Raison": "tendance redevenue haussière"})

    fin, p = h.index[-1], close[-1]
    fv = frais.courtage(q * p, cfg) if q else 0.0
    final = q * p - fv + especes
    flux.append((fin, final))
    return Resultat(ticker, h.index[i0], fin, investi, final, frais_tot + fv, ordres, comparaison.tri(flux), jrn)


def comparer_ligne(h, debut, montant, ticker, cfg) -> dict | None:
    a, b = conserver(h, debut, montant, ticker, cfg), suivre(h, debut, montant, ticker, cfg)
    if a is None or b is None:
        return None
    return {"Ticker": ticker, "Début": a.debut, "Jours": (a.fin - a.debut).days,
            "Conserver : gain": a.gain, "Conserver : TRI": a.tri,
            "Signaux : gain": b.gain, "Signaux : TRI": b.tri, "Signaux : apport": b.investi,
            "Signaux : ordres": b.ordres, "Signaux : frais": b.frais,
            "Écart": b.gain - a.gain, "_journal": b.journal}


def tester(lignes: list[tuple[str, pd.Timestamp, float]], historiques: dict[str, pd.DataFrame], cfg: dict) -> pd.DataFrame:
    """`lignes` : (ticker, date de début, montant). Une ligne de résultat par ticker."""
    res = [comparer_ligne(historiques[t], d, m, t, cfg) for t, d, m in lignes if t in historiques]
    return pd.DataFrame([r for r in res if r])


VARIANTES = {
    "stop_loss_pct": [10, 15, 25, 1000],             # 1000 = pas de stop-loss
    "trailing_stop_pct": [8, 10, 15, 1000],          # 1000 = pas de stop suiveur
}


def variantes(lignes, historiques, cfg, progression=None) -> pd.DataFrame:
    """Gain total des signaux pour chaque combinaison de réglages de stop (les autres réglages inchangés).
    `progression(fraction)` est appelée après chaque combinaison."""
    rows = []
    combos = list(itertools.product(VARIANTES["stop_loss_pct"], VARIANTES["trailing_stop_pct"]))
    if (cfg["stop_loss_pct"], cfg["trailing_stop_pct"]) not in combos:
        combos.append((cfg["stop_loss_pct"], cfg["trailing_stop_pct"]))   # toujours inclure les réglages actuels
    for n, (sl, ts) in enumerate(combos, 1):
        if progression:
            progression(n / len(combos))
        c = cfg | {"stop_loss_pct": sl, "trailing_stop_pct": ts}
        r = tester(lignes, historiques, c)
        if r.empty:
            continue
        rows.append({"Stop-loss": "aucun" if sl >= 1000 else f"−{sl} %",
                     "Stop suiveur": "aucun" if ts >= 1000 else f"−{ts} %",
                     "Gain des signaux": r["Signaux : gain"].sum(), "Gain en conservant": r["Conserver : gain"].sum(),
                     "Ordres": int(r["Signaux : ordres"].sum()), "Frais": r["Signaux : frais"].sum(),
                     "_actuel": sl == cfg["stop_loss_pct"] and ts == cfg["trailing_stop_pct"]})
    out = pd.DataFrame(rows)
    if not out.empty:
        out["Écart"] = out["Gain des signaux"] - out["Gain en conservant"]
        out = out.sort_values("Gain des signaux", ascending=False)
    return out

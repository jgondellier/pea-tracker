"""Moteur de signaux : règles simples et transparentes, calculées sur l'historique de cours.

Ce n'est PAS un conseil en investissement : chaque signal affiche les règles qui l'ont déclenché
pour que tu puisses juger toi-même.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd


@dataclass
class Signal:
    action: str            # "VENDRE", "ALLÉGER", "RENFORCER", "CONSERVER"
    score: int             # >0 = pression acheteuse, <0 = pression vendeuse
    raisons: list[str] = field(default_factory=list)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return (100 - 100 / (1 + rs)).fillna(100)


# Colonne → durée (jours calendaires) des cours moyens utilisés par la règle « cours vs moyenne »
MOYENNES_LONGUES = {"MOY_3M": 91, "MOY_6M": 182, "MOY_12M": 365}
LIBELLES_MOYENNES = {"MOY_3M": "3 mois", "MOY_6M": "6 mois", "MOY_12M": "12 mois"}


def indicateurs(hist: pd.DataFrame) -> pd.DataFrame:
    """Ajoute SMA50, SMA200, RSI14 et bandes de Bollinger (20, 2σ) à un historique (colonne Close)."""
    df = hist.copy()
    c = df["Close"]
    df["SMA50"] = c.rolling(50).mean()
    df["SMA200"] = c.rolling(200).mean()
    df["RSI14"] = rsi(c)
    mid = c.rolling(20).mean()
    std = c.rolling(20).std()
    df["BB_haut"] = mid + 2 * std
    df["BB_bas"] = mid - 2 * std
    # Cours moyens sur 3, 6 et 12 mois glissants (NaN tant que l'historique ne couvre pas la période)
    if isinstance(df.index, pd.DatetimeIndex) and len(df):
        couvert = df.index - df.index[0]
        for nom, jours in MOYENNES_LONGUES.items():
            m = c.rolling(f"{jours}D").mean()
            df[nom] = m.where(couvert >= pd.Timedelta(days=jours - 7))
    else:
        for nom in MOYENNES_LONGUES:
            df[nom] = np.nan
    return df


PERIODES_MOYENNE = {"1 sem.": 7, "1 mois": 30, "3 mois": 91}
# Moyennes affichées dans le détail : les courtes ci-dessus + celles de la règle 6 et 12 mois
MOYENNES_AFFICHEES = PERIODES_MOYENNE | {"6 mois": MOYENNES_LONGUES["MOY_6M"], "12 mois": MOYENNES_LONGUES["MOY_12M"]}


def moyennes(df: pd.DataFrame) -> dict[str, float]:
    """Prix moyen de clôture sur la dernière semaine, le dernier mois et les 3 derniers mois (jours calendaires)."""
    fin = df.index[-1]
    return {
        nom: float(df.loc[df.index > fin - pd.Timedelta(days=jours), "Close"].mean())
        for nom, jours in PERIODES_MOYENNE.items()
    }


def evaluer(df: pd.DataFrame, pru: float, date_achat: pd.Timestamp | None, cfg: dict,
            perf_nette: float | None = None) -> Signal:
    """Évalue une ligne du portefeuille.

    df   : historique enrichi par indicateurs()
    pru  : prix de revient unitaire (frais d'achat inclus)
    cfg  : seuils (voir config.yaml)
    perf_nette : performance en % si l'on vendait maintenant, frais de vente déduits (sinon cours/PRU)
    """
    last = df.iloc[-1]
    prix = float(last["Close"])
    perf = (prix / pru - 1) * 100
    raisons: list[str] = []
    score = 0

    # --- Plus haut depuis l'achat (pour le stop suiveur)
    depuis = df if date_achat is None else df[df.index >= date_achat]
    if depuis.empty:
        depuis = df
    plus_haut = float(depuis["Close"].max())
    recul = (prix / plus_haut - 1) * 100

    # 1) Stop-loss dur par rapport au PRU
    if perf <= -cfg["stop_loss_pct"]:
        score -= 3
        raisons.append(f"Stop-loss : {perf:.1f} % sous le PRU (seuil −{cfg['stop_loss_pct']} %)")

    # 2) Stop suiveur : protège un gain déjà acquis
    gain_max = (plus_haut / pru - 1) * 100
    if gain_max >= cfg["trailing_active_pct"] and recul <= -cfg["trailing_stop_pct"]:
        score -= 3
        raisons.append(
            f"Stop suiveur : recul de {abs(recul):.1f} % depuis le plus haut ({plus_haut:.2f} €) "
            f"alors que la ligne a fait jusqu'à +{gain_max:.1f} %"
        )

    # 3) Objectif de gain atteint (net des frais de vente si connu)
    pn = perf if perf_nette is None else perf_nette
    if pn >= cfg["take_profit_pct"]:
        score -= 1
        raisons.append(f"Objectif atteint : +{pn:.1f} % net de frais (cible +{cfg['take_profit_pct']} %)")

    # 4) RSI : sur-achat / sur-vente
    r = float(last["RSI14"])
    if r >= cfg["rsi_haut"]:
        score -= 1
        raisons.append(f"RSI {r:.0f} : sur-achat (≥ {cfg['rsi_haut']})")
    elif r <= cfg["rsi_bas"]:
        score += 1
        raisons.append(f"RSI {r:.0f} : survente (≤ {cfg['rsi_bas']})")

    # 5) Bollinger
    if not np.isnan(last["BB_haut"]):
        if prix > last["BB_haut"]:
            score -= 1
            raisons.append("Cours au-dessus de la bande de Bollinger haute")
        elif prix < last["BB_bas"]:
            score += 1
            raisons.append("Cours sous la bande de Bollinger basse")

    # 6) Tendance de fond (SMA200) : filtre anti « couteau qui tombe »
    tendance_ok = True
    if not np.isnan(last["SMA200"]):
        if prix < last["SMA200"]:
            tendance_ok = False
            score -= 1
            raisons.append(f"Sous la moyenne 200 jours ({last['SMA200']:.2f} €) : tendance baissière")
        else:
            raisons.append(f"Au-dessus de la moyenne 200 jours ({last['SMA200']:.2f} €) : tendance haussière")
        # croisements récents (5 dernières séances)
        recent = df.tail(6)
        diff = (recent["SMA50"] - recent["SMA200"]).dropna()
        if len(diff) >= 2 and np.sign(diff.iloc[0]) != np.sign(diff.iloc[-1]):
            if diff.iloc[-1] > 0:
                score += 2
                raisons.append("Croisement doré récent (SMA50 passe au-dessus de SMA200)")
            else:
                score -= 2
                raisons.append("Croisement de la mort récent (SMA50 passe sous SMA200)")

    # 7) Cours face à sa moyenne 3, 6 et 12 mois : sous la moyenne → acheter, au-dessus → vendre
    ecart_min = cfg.get("ecart_moyenne_pct", 5)
    for col, lib in LIBELLES_MOYENNES.items():
        m = last.get(col, np.nan)
        if m is None or np.isnan(m) or m <= 0:
            continue
        ecart = (prix / m - 1) * 100
        if ecart <= -ecart_min:
            if tendance_ok:
                score += 1
                raisons.append(f"{ecart:.1f} % sous le cours moyen {lib} ({m:.2f} €) : plutôt acheter")
            else:   # même filtre que le renfort : pas d'achat quand la tendance de fond est cassée
                raisons.append(f"{ecart:.1f} % sous le cours moyen {lib} ({m:.2f} €), "
                               "mais tendance baissière : achat non conseillé")
        elif ecart >= ecart_min:
            score -= 1
            raisons.append(f"+{ecart:.1f} % au-dessus du cours moyen {lib} ({m:.2f} €) : plutôt vendre")

    # 8) Renforcement : sous le PRU mais tendance de fond intacte → moyenne à la baisse
    if -cfg["stop_loss_pct"] < perf <= -cfg["renfort_pct"] and tendance_ok:
        score += 2
        raisons.append(
            f"{perf:.1f} % sous le PRU avec tendance de fond intacte : renforcer baisserait le PRU"
        )

    # --- Décision
    if any(x.startswith(("Stop-loss", "Stop suiveur")) for x in raisons):
        action = "VENDRE"
    elif score <= -2:
        action = "ALLÉGER"
    elif score >= 2:
        action = "RENFORCER"
    else:
        action = "CONSERVER"
    return Signal(action, score, raisons)

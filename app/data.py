"""Accès aux données : opérations (CSV local), réglages (YAML) et cours (Yahoo Finance via yfinance)."""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import yaml

import journal

DATA_DIR = Path(os.environ.get("PEA_DATA_DIR", Path(__file__).resolve().parent.parent / "data"))
OPERATIONS = DATA_DIR / "operations.csv"
ANCIEN_PORTEFEUILLE = DATA_DIR / "portefeuille.csv"
CONFIG = DATA_DIR / "config.yaml"

CONFIG_DEFAUT = {
    # signaux
    "stop_loss_pct": 15,        # vendre si le cours passe X % sous le PRU
    "trailing_active_pct": 15,  # le stop suiveur s'active une fois la ligne montée de X %
    "trailing_stop_pct": 10,    # ... puis vendre si recul de X % depuis le plus haut
    "take_profit_pct": 30,      # signaler un allègement au-delà de +X % net de frais
    "renfort_pct": 8,           # envisager un renfort à partir de −X % sous le PRU
    "rsi_haut": 70,
    "rsi_bas": 30,
    "ecart_moyenne_pct": 5,     # cours à ±X % de sa moyenne 3/6/12 mois → pousse à acheter / vendre
    "historique": "2y",
    # frais
    "formule": "Progress",      # Starter, Progress, Trader Pro, Personnalisée
    "frais_fixe": 0.0,          # formule personnalisée
    "frais_pct": 0.0,
    "ttf_tickers": [],          # valeurs françaises > 1 Md€ de capitalisation (pas les ETF)
    "montant_renfort": 1000,    # montant simulé pour un renfort
    # analyse
    "reference": "DCAM.PA",     # ETF de comparaison
    "backtest_annees": 3,       # durée du test des signaux « sur N ans »
    # suivi du PEA
    "date_ouverture": None,     # date d'ouverture du plan (sinon : première opération)
    "repartition": {},          # corrections ticker → {type, secteur, zone}
}


def charger_config() -> dict:
    cfg = dict(CONFIG_DEFAUT)
    if CONFIG.exists():
        cfg.update(yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {})
    return cfg


def sauver_config(cfg: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")


def _ancien_portefeuille() -> pd.DataFrame:
    df = pd.read_csv(ANCIEN_PORTEFEUILLE, sep=None, engine="python", encoding="utf-8")
    df.columns = [c.strip().lower() for c in df.columns]
    for c in ("quantite", "pru"):
        df[c] = pd.to_numeric(df[c].astype(str).str.replace(",", ".").str.replace(" ", ""), errors="coerce")
    df["date_achat"] = journal.lire_dates(df["date_achat"]) if "date_achat" in df else pd.NaT
    return df.dropna(subset=["ticker", "quantite", "pru"])


def charger_operations() -> pd.DataFrame:
    """Charge les opérations ; à la première ouverture, reprend l'ancien portefeuille.csv."""
    if OPERATIONS.exists():
        df = pd.read_csv(OPERATIONS, sep=None, engine="python", encoding="utf-8", dtype=str)
        return journal.normaliser(df)
    if ANCIEN_PORTEFEUILLE.exists():
        ops = journal.normaliser(journal.depuis_portefeuille(_ancien_portefeuille()))
        sauver_operations(ops)
        ANCIEN_PORTEFEUILLE.rename(ANCIEN_PORTEFEUILLE.with_suffix(".csv.migre"))
        return ops
    return journal.normaliser(pd.DataFrame(columns=journal.COLONNES))


def sauver_operations(ops: pd.DataFrame) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = journal.normaliser(ops)
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    tmp = OPERATIONS.with_suffix(".tmp")
    out.to_csv(tmp, index=False, encoding="utf-8")
    tmp.replace(OPERATIONS)


def historique(ticker: str, periode: str = "2y", debut: pd.Timestamp | None = None) -> pd.DataFrame:
    """Cours de clôture quotidiens. Si `debut` est donné, remonte au moins jusque-là (moins 300 jours
    pour que les moyennes 200 jours soient calculables)."""
    import yfinance as yf

    tk = yf.Ticker(ticker)
    if debut is not None:
        start = min(pd.Timestamp(debut) - pd.Timedelta(days=300),
                    pd.Timestamp.today() - pd.Timedelta(days={"1y": 365, "2y": 730, "5y": 1826}.get(periode, 730)))
        df = tk.history(start=start.strftime("%Y-%m-%d"), auto_adjust=False)
    else:
        df = tk.history(period=periode, auto_adjust=False)
    if df.empty:
        raise ValueError(f"Aucune donnée pour {ticker}")
    df.index = df.index.tz_localize(None).normalize()
    return df[["Close"]]


def rechercher_ticker(isin_ou_nom: str) -> list[dict]:
    """Trouve le ticker Yahoo à partir d'un ISIN ou d'un nom (ex. FR0000120271 → TTE.PA)."""
    import yfinance as yf

    try:
        res = yf.Search(isin_ou_nom, max_results=8).quotes
    except Exception:
        return []
    return [
        {"ticker": q.get("symbol"), "nom": q.get("shortname") or q.get("longname"),
         "place": q.get("exchange"), "type": q.get("quoteType")}
        for q in res
    ]

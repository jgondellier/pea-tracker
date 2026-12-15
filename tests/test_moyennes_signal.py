"""Règle « cours face à sa moyenne 3, 6 et 12 mois »."""
import numpy as np
import pandas as pd

import data
import signals

CFG = dict(data.CONFIG_DEFAUT)


def _hist(close):
    idx = pd.bdate_range(end="2026-12-11", periods=len(close))
    return signals.indicateurs(pd.DataFrame({"Close": close}, index=idx))


def test_colonnes_nan_si_historique_trop_court():
    h = _hist(np.full(100, 50.0))           # ~5 mois de séances
    assert not np.isnan(h["MOY_3M"].iloc[-1])
    assert np.isnan(h["MOY_6M"].iloc[-1]) and np.isnan(h["MOY_12M"].iloc[-1])


def test_cours_sous_les_moyennes_pousse_a_acheter():
    # tendance de fond haussière (au-dessus de la moyenne 200 j) puis repli récent
    h = _hist(np.r_[np.linspace(20, 120, 400), np.full(3, 98.0)])
    s = signals.evaluer(h, pru=80, date_achat=None, cfg=CFG)
    raisons = [r for r in s.raisons if "cours moyen" in r]
    assert sum("plutôt acheter" in r for r in raisons) >= 2


def test_pas_d_achat_si_tendance_cassee():
    h = _hist(np.r_[np.full(400, 100.0), np.full(3, 85.0)])
    s = signals.evaluer(h, pru=80, date_achat=None, cfg=CFG)
    raisons = [r for r in s.raisons if "cours moyen" in r]
    assert len(raisons) == 3 and all("achat non conseillé" in r for r in raisons)


def test_cours_au_dessus_des_moyennes_pousse_a_vendre():
    h = _hist(np.r_[np.full(400, 100.0), np.full(3, 115.0)])
    s = signals.evaluer(h, pru=110, date_achat=None, cfg=CFG)
    raisons = [r for r in s.raisons if "cours moyen" in r]
    assert len(raisons) == 3 and all("vendre" in r for r in raisons)


def test_ecart_sous_le_seuil_ignore():
    h = _hist(np.r_[np.full(400, 100.0), np.full(3, 102.0)])
    s = signals.evaluer(h, pru=100, date_achat=None, cfg=CFG)
    assert not any("cours moyen" in r for r in s.raisons)


def test_detail_affiche_moyennes_6_et_12_mois():
    import analyse
    import fixtures
    an = analyse.analyser(fixtures.operations_demo(), CFG, fixtures.faux_historique)
    r = an.positions.iloc[0]
    for k in signals.MOYENNES_AFFICHEES:
        assert f"Moy. {k}" in r.index
    h = an.historiques[r["Ticker"]]
    assert r["Moy. 12 mois"] == h["MOY_12M"].iloc[-1]

import numpy as np
import pandas as pd
import pytest

import analyse
import backtest
import comparaison
import data
import fixtures
import frais
import signals

CFG = data.CONFIG_DEFAUT | {"formule": "Progress"}


def test_tri():
    a, b = pd.Timestamp("2025-01-01"), pd.Timestamp("2026-01-01")
    assert comparaison.tri([(a, -1000), (b, 1100)]) == pytest.approx(0.10, abs=1e-3)
    assert comparaison.tri([(a, -1000), (b, 500)]) == pytest.approx(-0.5, abs=1e-3)
    assert comparaison.tri([(a, 1000)]) is None


def test_reference_identique_au_portefeuille():
    """Si l'ETF de référence est la seule ligne détenue, les deux côtés doivent coïncider."""
    h = fixtures.faux_historique("CW8.PA")
    d = h.index[-300]
    p = float(h["Close"].loc[d])
    ops = pd.DataFrame([{"date": d, "type": "ACHAT", "ticker": "CW8.PA", "quantite": 10, "prix": p,
                         "courtage": frais.courtage(10 * p, CFG), "ttf": 0}])
    an = analyse.analyser(ops, CFG, lambda t, per, deb=None: h)
    c = comparaison.comparer(an, h["Close"], "CW8.PA", CFG)
    assert c.gain_ref == pytest.approx(c.gain_toi, abs=0.05)
    assert c.tri_ref == pytest.approx(c.tri_toi, abs=1e-3)
    assert c.serie.iloc[-1, 0] == pytest.approx(c.serie.iloc[-1, 1], abs=0.05)


def test_comparaison_avec_vente():
    an = analyse.analyser(fixtures.operations_demo(), CFG, fixtures.faux_historique)
    c = comparaison.comparer(an, fixtures.faux_historique("DCAM.PA")["Close"], "DCAM.PA", CFG)
    assert c.investi > 0 and len(c.serie) == len(an.serie)
    assert set(c.par_ligne["Ticker"]) <= set(an.journal.positions)


def _krach():
    idx = pd.bdate_range(end="2026-12-11", periods=800)
    t = np.arange(800)
    return signals.indicateurs(pd.DataFrame({"Close": np.r_[100 + t[:500] * 0.1, 150 - (t[500:] - 500) * 0.3]},
                                            index=idx))


def test_signaux_limitent_un_krach():
    h = _krach()
    r = backtest.comparer_ligne(h, h.index[520], 1000, "X.PA", CFG)
    assert r["Signaux : gain"] > r["Conserver : gain"] + 300
    assert any(o["Ordre"] == "Vente" for o in r["_journal"])


def test_pas_de_regard_vers_le_futur():
    """Les ordres passés avant une date ne doivent pas changer si l'on coupe l'historique à cette date."""
    h = fixtures.faux_historique("BNP.PA")
    debut, coupure = h.index[400], h.index[700]
    complet = backtest.suivre(h, debut, 1000, "BNP.PA", CFG).journal
    tronque = backtest.suivre(signals.indicateurs(h[["Close"]].loc[:coupure]), debut, 1000, "BNP.PA", CFG).journal
    avant = lambda j: [(o["Date"], o["Ordre"], o["Quantité"]) for o in j if o["Date"] <= coupure]
    assert avant(complet) == avant(tronque)


def test_conserver_frais_compris():
    h = _krach()
    r = backtest.conserver(h, h.index[100], 1000, "X.PA", CFG)
    q = int(1000 // h["Close"].iloc[100])
    attendu = q * h["Close"].iloc[-1] - frais.courtage(q * h["Close"].iloc[-1], CFG) \
        - (q * h["Close"].iloc[100] + frais.courtage(q * h["Close"].iloc[100], CFG))
    assert r.gain == pytest.approx(attendu)


def test_variantes_incluent_les_reglages_actuels():
    hs = {k: fixtures.faux_historique(k) for k in ["BNP.PA", "EN.PA"]}
    v = backtest.variantes([(k, h.index[600], 1000) for k, h in hs.items()], hs, CFG | {"stop_loss_pct": 12})
    assert v["_actuel"].sum() == 1 and len(v) == 17

import pandas as pd
import pytest

import frais


@pytest.mark.parametrize("formule,montant,premier,attendu", [
    ("Progress", 2000, False, 4.90),
    ("Progress", 500, False, 2.50),      # plafond PEA 0,5 %
    ("Progress", 5000, False, 7.50),
    ("Starter", 400, True, 0.0),
    ("Starter", 400, False, 1.40),
    ("Starter", 800, True, 2.80),
    ("Trader Pro", 8000, False, 9.50),
    ("Trader Pro", 20000, False, 20.0),
])
def test_courtage(formule, montant, premier, attendu):
    assert frais.courtage(montant, {"formule": formule}, premier) == pytest.approx(attendu)


def test_ttf_taux_et_perimetre():
    cfg = {"ttf_tickers": ["TTE.PA"]}
    assert frais.ttf(1000, "TTE.PA", cfg, pd.Timestamp("2025-06-01")) == 4.0
    assert frais.ttf(1000, "TTE.PA", cfg, pd.Timestamp("2025-01-01")) == 3.0
    assert frais.ttf(1000, "CW8.PA", cfg) == 0.0
    assert frais.estimer("VENTE", 10, 100, "TTE.PA", cfg)["ttf"] == 0.0


def test_seuil_rentabilite_couvre_les_frais():
    cfg = {"formule": "Progress"}
    s = frais.seuil_rentabilite(10, 1107.9, cfg)
    assert 10 * s - frais.courtage(10 * s, cfg) == pytest.approx(1107.9, abs=0.01)


def test_premier_ordre_du_mois():
    ops = pd.DataFrame([{"date": pd.Timestamp("2026-12-02"), "type": "ACHAT"}])
    assert not frais.premier_ordre_du_mois(ops, pd.Timestamp("2026-12-20"))
    assert frais.premier_ordre_du_mois(ops, pd.Timestamp("2027-01-05"))


def test_preparer_ordre_starter():
    cfg = {"formule": "Starter"}
    deja = pd.DataFrame([{"date": pd.Timestamp("2026-12-11"), "type": "ACHAT"}])
    r = frais.preparer_ordre("ACHAT", 400, "X", False, cfg, "2026-12-20", deja)
    assert r["courtage"] == 1.40 and "01/01" in r["conseils"][0]
    r = frais.preparer_ordre("ACHAT", 400, "X", False, cfg, "2027-01-05", deja)
    assert r["courtage"] == 0 and r["conseils"][0].startswith("✅")
    r = frais.preparer_ordre("ACHAT", 550, "X", True, cfg, "2027-01-05", deja)
    assert r["ttf"] == 2.20 and "500 €" in r["conseils"][0]
    assert r["hausse_necessaire"] == pytest.approx((1.93 + 2.20 + 1.93) / 550 * 100)


def test_comparer_formules():
    ops = pd.DataFrame([
        {"date": "2026-01-05", "type": "ACHAT", "quantite": 4, "prix": 100, "courtage": 0},
        {"date": "2026-01-20", "type": "ACHAT", "quantite": 10, "prix": 100, "courtage": 3.5},
        {"date": "2026-02-03", "type": "VENTE", "quantite": 4, "prix": 110, "courtage": 0},
    ])
    cf = frais.comparer_formules(ops).set_index("Formule")
    assert cf.loc["Starter", "Courtage"] == pytest.approx(3.5)            # 2 ordres gratuits (1er du mois ≤ 500 €)
    assert cf.loc["Progress", "Courtage"] == pytest.approx(2.0 + 4.9 + 2.2)  # 0,5 % plafond sur les petits ordres
    assert cf.loc["Trader Pro", "Courtage"] == pytest.approx(2.0 + 5.0 + 2.2)
    assert cf.loc["Starter", "Payé réellement"] == 3.5

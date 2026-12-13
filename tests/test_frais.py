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

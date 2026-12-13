import pandas as pd
import pytest

import journal


def ops(*lignes):
    return pd.DataFrame(lignes)


def test_pru_et_plus_value_nette_calcul_a_la_main():
    j = journal.calculer(ops(
        {"date": "2025-01-15", "type": "ACHAT", "ticker": "AAA.PA", "quantite": 10, "prix": 100, "courtage": 4.9, "ttf": 3.0},
        {"date": "01/03/2025", "type": "achat", "ticker": "aaa.pa", "quantite": 10, "prix": "120,00", "courtage": 4.9, "ttf": 3.6},
        {"date": "2025-06-01", "type": "VENTE", "ticker": "AAA.PA", "quantite": 5, "prix": 130, "courtage": 3.25},
    ))
    assert j.erreurs == []
    v = j.ventes[0]
    # coût total 1007,90 + 1208,50 = 2216,40 pour 20 titres → PRU 110,82
    assert v["PRU (frais inclus)"] == pytest.approx(110.82)
    assert v["Plus-value brute"] == pytest.approx(650 - 550)
    assert v["Plus-value nette"] == pytest.approx(650 - 550 - 4.1 - 3.25)
    p = j.positions["AAA.PA"]
    assert p.quantite == 15 and p.pru == pytest.approx(110.82)


def test_solde_complet_remet_a_zero_et_especes():
    j = journal.calculer(ops(
        {"date": "2025-01-10", "type": "VERSEMENT", "montant": 5000},
        {"date": "2025-01-15", "type": "ACHAT", "ticker": "A", "quantite": 10, "prix": 100, "courtage": 5},
        {"date": "2025-02-15", "type": "VENTE", "ticker": "A", "quantite": 10, "prix": 90, "courtage": 5},
        {"date": "2025-03-01", "type": "DIVIDENDE", "ticker": "A", "montant": 12},
        {"date": "2025-04-01", "type": "FRAIS", "montant": 2},
        {"date": "2025-05-01", "type": "RETRAIT", "montant": 100},
    ))
    assert j.positions["A"].quantite == 0 and j.positions["A"].pru == 0
    assert j.total("pv_realisee_nette") == pytest.approx(900 - 5 - 1005)
    assert j.especes == pytest.approx(5000 - 1005 + 895 + 12 - 2 - 100)


def test_vente_superieure_a_la_position_signalee():
    j = journal.calculer(ops(
        {"date": "2025-01-15", "type": "ACHAT", "ticker": "A", "quantite": 5, "prix": 10},
        {"date": "2025-02-15", "type": "VENTE", "ticker": "A", "quantite": 8, "prix": 12},
    ))
    assert len(j.erreurs) == 1 and j.ventes[0]["Quantité"] == 5


def test_dates_iso_et_francaises():
    d = journal.lire_dates(pd.Series(["2025-06-01", "01/06/2025", "1/6/2025", "nimporte"]))
    assert d.iloc[0] == d.iloc[1] == d.iloc[2] == pd.Timestamp("2025-06-01")
    assert pd.isna(d.iloc[3])


def test_reprise_ancien_portefeuille():
    pf = pd.DataFrame([{"nom": "X", "ticker": "X.PA", "quantite": 3, "pru": 50.0, "date_achat": pd.Timestamp("2024-01-01")}])
    j = journal.calculer(journal.depuis_portefeuille(pf))
    assert j.positions["X.PA"].pru == 50.0

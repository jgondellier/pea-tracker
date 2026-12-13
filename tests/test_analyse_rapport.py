import os
from datetime import date

import pytest

import analyse
import data
import fixtures
import rapport

CFG = data.CONFIG_DEFAUT | {"ttf_tickers": ["TTE.PA", "AI.PA", "SU.PA", "MC.PA"]}


def test_coherence_des_totaux():
    an = analyse.analyser(fixtures.operations_demo(), CFG, fixtures.faux_historique)
    assert an.erreurs == []
    rs = an.resume
    # le gain cumulé du graphique (latent avant frais de vente) = gain total net + frais de vente estimés
    assert an.serie["Gain cumulé"].iloc[-1] == pytest.approx(rs["gain_total_net"] + rs["frais_vente_estimes"])
    # la somme des gains annuels retombe sur le gain cumulé
    assert an.par_annee["Gain de l'année (réalisé + latent)"].sum() == pytest.approx(an.serie["Gain cumulé"].iloc[-1])
    # par ligne = total
    assert an.par_ligne["Gain total net"].sum() == pytest.approx(rs["gain_total_net"] + rs["autres_frais"])
    assert set(an.par_ligne["Statut"]) == {"Détenue", "Soldée"}


def test_calendrier_euronext():
    assert rapport.paques(2027) == date(2027, 3, 28)
    assert not rapport.jour_de_bourse(date(2027, 3, 26))   # Vendredi saint
    assert not rapport.jour_de_bourse(date(2026, 12, 25))
    assert not rapport.jour_de_bourse(date(2026, 12, 19))  # samedi
    assert rapport.jour_de_bourse(date(2026, 12, 14))


def test_rapport_genere_et_signale_les_changements(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "DATA_DIR", tmp_path)
    monkeypatch.setattr(data, "OPERATIONS", tmp_path / "operations.csv")
    monkeypatch.setattr(rapport, "ETAT", tmp_path / "derniers_signaux.json")
    monkeypatch.setenv("SMTP_HOST", "smtp.test")
    monkeypatch.setenv("MAIL_TO", "moi@test.fr")
    data.sauver_operations(fixtures.operations_demo())
    envoyes = []
    monkeypatch.setattr(rapport, "envoyer", lambda s, c, cfg: envoyes.append((s, c)))
    (tmp_path / "derniers_signaux.json").write_text('{"TTE.PA": "RENFORCER"}')
    assert "envoyé" in rapport.executer(fixtures.faux_historique)
    sujet, corps = envoyes[0]
    assert sujet.startswith("⚠️ 1 signal")
    assert "Gain total net" in corps and "TotalEnergies" in corps

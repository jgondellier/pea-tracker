import json
from datetime import datetime

import pandas as pd
import pytest

import analyse
import data
import fiscalite
import fixtures
import importation
import notifications
import rapport
import repartition
import test_import

CFG = data.CONFIG_DEFAUT | {"formule": "Starter"}


# ------------------------------------------------------------------ notifications
def test_charge_script_et_notify(monkeypatch):
    monkeypatch.setenv("HA_SERVICE", "script.notifier")
    chemin, corps = notifications.charge("T", "M", "important", "pea-X")
    assert chemin == "/api/services/script/notifier"
    assert corps == {"titre": "T", "message": "M", "niveau": "important", "cible": "parents", "tag": "pea-X"}
    monkeypatch.setenv("HA_SERVICE", "notify.mobile_app_tel")
    chemin, corps = notifications.charge("T", "M", "info", "t")
    assert chemin == "/api/services/notify/mobile_app_tel" and corps == {"title": "T", "message": "M", "data": {"tag": "t"}}


def test_alertes_seulement_sur_changement():
    pos = pd.DataFrame([
        {"Ticker": "A", "Ligne": "Alpha", "Signal": "VENDRE", "Cours": 12.5, "Perf nette %": -16.2, "_raisons": ["Stop-loss"]},
        {"Ticker": "B", "Ligne": "Beta", "Signal": "RENFORCER", "Cours": 3.0, "Perf nette %": -9.0, "_raisons": []},
        {"Ticker": "C", "Ligne": "Gamma", "Signal": "CONSERVER", "Cours": 1.0, "Perf nette %": 0.0, "_raisons": []},
    ])
    a = notifications.alertes_signaux(pos, {"A": "CONSERVER", "B": "RENFORCER", "C": "VENDRE"})
    assert [x["ticker"] for x in a] == ["A"]
    assert a[0]["niveau"] == "important" and a[0]["message"].startswith("12,50 € (-16,2 % net")


# ------------------------------------------------------------------ planificateur
@pytest.fixture
def donnees(tmp_path, monkeypatch):
    for mod, attr, nom in [(data, "DATA_DIR", ""), (data, "OPERATIONS", "operations.csv"), (data, "CONFIG", "config.yaml"),
                           (rapport, "ETAT", "derniers_signaux.json"), (rapport, "ETAT_ALERTES", "alertes.json"),
                           (rapport, "DOSSIER_IMPORT", "import"), (rapport, "JOURNAL_IMPORT", "import/journal.json")]:
        monkeypatch.setattr(mod, attr, tmp_path / nom if nom else tmp_path)
    monkeypatch.setenv("HA_URL", "http://ha:8123")
    monkeypatch.setenv("HA_TOKEN", "x")
    monkeypatch.setenv("RAPPORT_HEURE", "18:00")
    data.sauver_config(CFG)
    return tmp_path


def test_import_automatique_depuis_le_dossier(donnees, monkeypatch):
    envoyees = []
    monkeypatch.setattr(notifications, "envoyer", lambda *a, **k: envoyees.append(a))
    (donnees / "import").mkdir()
    contenu, _ = test_import.export_fortuneo("csv")
    (donnees / "import" / "export.csv").write_bytes(contenu)
    (donnees / "import" / "casse.xlsx").write_bytes(b"pas un excel")
    rapports = rapport.importer_depot()
    assert len(data.charger_operations()) == 15
    assert sorted(p.name.split("_", 1)[1] for p in (donnees / "import" / "traites").iterdir()) == ["export.csv"]
    assert len(list((donnees / "import" / "erreurs").iterdir())) == 1
    assert {"BNP.PA", "RI.PA"} <= set(data.charger_config()["ttf_tickers"])
    assert len(envoyees) == 2 and any("15 opération(s) ajoutée(s)" in e[1] for e in envoyees)
    # second dépôt du même export : rien d'ajouté
    (donnees / "import" / "export2.csv").write_bytes(contenu)
    rapport.importer_depot()
    assert len(data.charger_operations()) == 15
    assert len(json.loads((donnees / "import" / "journal.json").read_text())) == 3


def test_tick_alertes_en_seance_et_rapport_une_fois(donnees, monkeypatch):
    data.sauver_operations(fixtures.operations_demo())
    alertes, rapports = [], []
    monkeypatch.setattr(rapport, "verifier_alertes", lambda h=None: alertes.append(1) or [])
    monkeypatch.setattr(rapport, "executer", lambda h=None: rapports.append(1) or "ok")
    lundi = lambda h, m: datetime(2026, 12, 14, h, m, tzinfo=rapport.PARIS)
    etat = rapport.tick(lundi(8, 0), {})                     # avant la séance : rien
    assert alertes == [] and rapports == []
    etat = rapport.tick(lundi(10, 0), etat)                  # séance : vérification
    etat = rapport.tick(lundi(10, 10), etat)                 # moins de 30 min après : non
    etat = rapport.tick(lundi(10, 31), etat)                 # 31 min après : oui
    assert len(alertes) == 2
    etat = rapport.tick(lundi(18, 5), etat)                  # rapport du jour
    etat = rapport.tick(lundi(18, 10), etat)                 # pas deux fois
    assert len(rapports) == 1 and len(alertes) == 2
    rapport.tick(datetime(2026, 12, 19, 10, 0, tzinfo=rapport.PARIS), etat)   # samedi : rien
    assert len(alertes) == 2


def test_verifier_alertes_premier_passage_silencieux(donnees):
    data.sauver_operations(fixtures.operations_demo())
    envois = []
    assert rapport.verifier_alertes(fixtures.faux_historique, lambda *a: envois.append(a)) == []
    etat = json.loads((donnees / "alertes.json").read_text())
    etat = {t: "CONSERVER" for t in etat}                    # simule des signaux précédents différents
    (donnees / "alertes.json").write_text(json.dumps(etat))
    alertes = rapport.verifier_alertes(fixtures.faux_historique, lambda *a: envois.append(a))
    assert len(envois) == len(alertes) == sum(1 for v in json.loads((donnees / "alertes.json").read_text()).values()
                                               if v != "CONSERVER")


# ------------------------------------------------------------------ fiscalité
def _an():
    return analyse.analyser(fixtures.operations_demo(), CFG, fixtures.faux_historique)


def test_cinq_ans_et_versements():
    an = _an()
    e = fiscalite.etat(an, "2024-02-01", "2026-12-14")
    assert e.cinq_ans == pd.Timestamp("2029-02-01") and not e.versements_estimes
    assert e.versements == 15000
    assert e.jours_restants == (pd.Timestamp("2029-02-01") - pd.Timestamp("2026-12-14")).days


def test_retrait_avant_et_apres_5_ans():
    e = fiscalite.EtatPEA(pd.Timestamp("2025-01-01"), pd.Timestamp("2030-01-01"), 0, 10000, False, 15000, 5000)
    avant = fiscalite.retrait(e, 3000, "2026-12-14")
    assert avant["cloture"] and avant["part_gain"] == pytest.approx(1000)
    assert avant["prelevements_sociaux"] == pytest.approx(186) and avant["impot_revenu"] == pytest.approx(128)
    apres = fiscalite.retrait(e, 3000, "2030-06-01")
    assert not apres["cloture"] and apres["impot_revenu"] == 0 and apres["net"] == pytest.approx(3000 - 186)


def test_versements_estimes_sans_versement_saisi():
    ops = fixtures.operations_demo()
    ops = ops[ops["type"] != "VERSEMENT"]
    an = analyse.analyser(ops, CFG, fixtures.faux_historique)
    e = fiscalite.etat(an)
    jr = an.journal
    achats = -(jr.total("achat_titres") + jr.total("courtage_achat") + jr.total("ttf"))
    assert e.versements_estimes and 0 < e.versements < achats


# ------------------------------------------------------------------ répartition
def test_repartition_et_concentration():
    infos = {"BNP.PA": {"sector": "Financial Services", "country": "France", "quoteType": "EQUITY"},
             "DCAM.PA": {"quoteType": "ETF", "longName": "Amundi PEA Monde (MSCI World)"}}
    meta = repartition.completer({"BNP.PA": "BNP PARIBAS ACT.A", "DCAM.PA": "AMUNDI PEA MONDE (MSCI World)",
                                  "XX.PA": "Inconnue"}, {}, lambda t: infos.get(t, {}))
    assert meta["BNP.PA"] == {"type": "Action", "secteur": "Finance", "zone": "France"}
    assert meta["DCAM.PA"] == {"type": "ETF", "secteur": "Diversifié (ETF)", "zone": "Monde"}
    assert meta["XX.PA"]["zone"] == "France"
    pos = pd.DataFrame([{"Ticker": "BNP.PA", "Ligne": "BNP", "Valeur": 700.0},
                        {"Ticker": "DCAM.PA", "Ligne": "Amundi", "Valeur": 300.0}])
    t = repartition.tableau(pos, meta, {"DCAM.PA": {"zone": "Monde (corrigé)"}})
    assert t.set_index("Ticker").loc["DCAM.PA", "Zone"] == "Monde (corrigé)"
    constats = " ".join(repartition.concentration(t))
    assert "BNP pèse 70 %" in constats and "30 % en ETF" in constats


# ------------------------------------------------------------------ 2.5.1 : sécurité
def test_webhook_sans_jeton(monkeypatch):
    import urllib.request
    monkeypatch.delenv("HA_URL", raising=False)
    monkeypatch.delenv("HA_TOKEN", raising=False)
    monkeypatch.setenv("HA_WEBHOOK_URL", "http://ha:8123/api/webhook/secret")
    vu = {}

    class Rep:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def faux(req, timeout=0):
        vu["url"], vu["corps"], vu["entetes"] = req.full_url, json.loads(req.data), dict(req.headers)
        return Rep()

    monkeypatch.setattr(urllib.request, "urlopen", faux)
    assert notifications.mode() == "webhook"
    notifications.envoyer("T", "M", "important", "pea-A")
    assert vu["url"].endswith("/api/webhook/secret")
    assert vu["corps"] == {"titre": "T", "message": "M", "niveau": "important", "tag": "pea-A", "cible": "parents"}
    assert "Authorization" not in vu["entetes"]


def test_demandes_de_l_appli_traitees_par_pea_rapport(donnees, monkeypatch):
    monkeypatch.setattr(rapport, "DEMANDES", donnees / "demandes.json")
    envois = []
    monkeypatch.setattr(notifications, "envoyer", lambda *a, **k: envois.append(a))
    monkeypatch.setattr(rapport, "executer", lambda h=None: "Rapport envoyé à moi@test.fr.")
    rapport.demander("test_notification")
    rapport.demander("rapport")
    etat = rapport.tick(datetime(2026, 12, 19, 10, 0, tzinfo=rapport.PARIS), {})   # même un samedi
    assert len(envois) == 1 and "envoyé" in etat["resultats"]["rapport"]
    assert not (donnees / "demandes.json").exists()
    assert etat["notif_mode"] == "jeton" and "vu" in etat


def test_compose_un_secret_par_conteneur():
    import yaml
    from pathlib import Path
    racine = Path(__file__).resolve().parent.parent
    c = yaml.safe_load((racine / "docker-compose.yml").read_text())["services"]
    assert c["pea-tracker"]["env_file"] == "app.env"
    assert c["pea-rapport"]["env_file"] == "rapport.env"
    assert c["watchtower"]["env_file"] == "watchtower.env"
    assert "--http-api-periodic-polls" not in c["watchtower"]["command"]       # pas de mise à jour nocturne
    assert all("no-new-privileges:true" in s.get("security_opt", []) for s in c.values())
    app_env = (racine / "app.env.example").read_text()
    assert "SMTP_PASSWORD" not in app_env and "HA_TOKEN" not in app_env and "HA_WEBHOOK_URL" not in app_env
    for f in ["app.env", "rapport.env", "watchtower.env"]:
        assert f in (racine / ".gitignore").read_text()

"""Rapport quotidien par mail (jours de bourse Euronext, après la clôture).

Usage :
  python rapport.py            → planificateur : tourne en continu, envoie à RAPPORT_HEURE les jours ouvrés
  python rapport.py --maintenant → envoie le rapport tout de suite (test)

Configuration par variables d'environnement (fichier rapport.env) :
  SMTP_HOST, SMTP_PORT (587 STARTTLS ou 465 SSL), SMTP_USER, SMTP_PASSWORD,
  MAIL_FROM (défaut SMTP_USER), MAIL_TO (plusieurs adresses séparées par des virgules),
  RAPPORT_HEURE (défaut 18:00, heure de Paris)
"""
from __future__ import annotations

import html
import json
import os
import smtplib
import ssl
import sys
import time
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import pandas as pd

import analyse
import data

PARIS = ZoneInfo("Europe/Paris")
ETAT = data.DATA_DIR / "derniers_signaux.json"
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
COULEURS = {"VENDRE": "#d62728", "ALLÉGER": "#ff7f0e", "CONSERVER": "#7f7f7f", "RENFORCER": "#2ca02c"}


# ------------------------------------------------------------------ Calendrier Euronext
def paques(annee: int) -> date:
    a, b, c = annee % 19, annee // 100, annee % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    mois = (h + l_ - 7 * m + 114) // 31
    jour = ((h + l_ - 7 * m + 114) % 31) + 1
    return date(annee, mois, jour)


def jour_de_bourse(j: date) -> bool:
    if j.weekday() >= 5:
        return False
    p = paques(j.year)
    feries = {date(j.year, 1, 1), p - timedelta(days=2), p + timedelta(days=1),
              date(j.year, 5, 1), date(j.year, 12, 25), date(j.year, 12, 26)}
    return j not in feries


# ------------------------------------------------------------------ Mise en forme
def eur(x: float) -> str:
    return f"{x:,.2f} €".replace(",", " ").replace(".", ",")


def pct(x: float) -> str:
    coul = "#2ca02c" if x > 0 else "#d62728" if x < 0 else "#555"
    return f"<span style='color:{coul}'>{x:+.2f} %</span>".replace(".", ",")


def construire(an: analyse.Analyse, precedents: dict) -> tuple[str, str]:
    res, erreurs, rs = an.positions, an.erreurs, an.resume
    valeur, jour_eur, jour_pct = rs["valeur_titres"], rs.get("jour_eur", 0.0), rs.get("jour_pct", 0.0)
    latent, latent_pct = rs["latent_net"], rs["latent_net"] / rs["cout_detenu"] * 100 if rs["cout_detenu"] else 0.0

    changes = [r for _, r in res.iterrows() if precedents.get(r["Ticker"]) not in (None, r["Signal"])]
    alertes = res[res["Signal"] != "CONSERVER"].sort_values("Score")

    sujet = f"PEA {datetime.now(PARIS):%d/%m} : {jour_pct:+.2f} % aujourd'hui, {eur(valeur)}".replace(".", ",", 1)
    if changes:
        sujet = f"⚠️ {len(changes)} signal(aux) changé(s) · " + sujet

    td = "padding:6px 8px;border-bottom:1px solid #eee;text-align:right;white-space:nowrap"
    tdl = td.replace("text-align:right", "text-align:left")
    lignes_html = ""
    for _, r in res.sort_values("Score").iterrows():
        nouveau = " 🆕" if r["Ticker"] in [c["Ticker"] for c in changes] else ""
        lignes_html += (
            f"<tr><td style='{tdl}'><b>{html.escape(str(r['Ligne']))}</b></td>"
            f"<td style='{td}'>{r['Cours']:.2f}</td><td style='{td}'>{pct(r['Jour %'])}</td>"
            f"<td style='{td}'>{pct(r['Perf nette %'])}</td>"
            f"<td style='{td}'>{r['Moy. 1 sem.']:.2f}</td><td style='{td}'>{r['Moy. 1 mois']:.2f}</td>"
            f"<td style='{td}'>{r['Moy. 3 mois']:.2f}</td>"
            f"<td style='{tdl}'>{html.escape(r['Tendance']).replace(' · ', '<br>')}</td>"
            f"<td style='{tdl};color:{COULEURS[r['Signal']]};font-weight:700'>{r['Signal']}{nouveau}</td></tr>"
        )

    bloc_alertes = ""
    for _, r in alertes.iterrows():
        avant = precedents.get(r["Ticker"])
        chg = f" <i>(hier : {avant})</i>" if avant and avant != r["Signal"] else ""
        items = "".join(f"<li>{html.escape(x)}</li>" for x in r["_raisons"])
        bloc_alertes += (
            f"<p style='margin:14px 0 4px'><b style='color:{COULEURS[r['Signal']]}'>{r['Signal']}</b> · "
            f"<b>{html.escape(str(r['Ligne']))}</b>{chg}</p><ul style='margin:0'>{items}</ul>"
        )
    if not bloc_alertes:
        bloc_alertes = "<p>Aucune alerte : toutes les lignes sont à « Conserver ».</p>"

    retard = [r["Ligne"] for _, r in res.iterrows() if r["_date"].date() < datetime.now(PARIS).date()]
    note_retard = (f"<p style='color:#a60'>Cours du jour pas encore disponibles pour : {', '.join(map(str, retard))} "
                   "(dernier cours connu utilisé).</p>" if retard else "")
    note_err = "".join(f"<p style='color:#a00'>⚠️ {html.escape(e)}</p>" for e in erreurs)

    corps = f"""<div style="font-family:-apple-system,Segoe UI,Roboto,sans-serif;max-width:760px;color:#222">
<h2 style="margin:0 0 4px">Mon PEA · {JOURS[datetime.now(PARIS).weekday()]} {datetime.now(PARIS):%d/%m/%Y}</h2>
<table style="margin:10px 0 18px;border-collapse:collapse"><tr>
<td style="padding-right:28px"><div style="color:#777;font-size:12px">Valorisation</div><div style="font-size:20px"><b>{eur(valeur)}</b></div></td>
<td style="padding-right:28px"><div style="color:#777;font-size:12px">Aujourd'hui</div><div style="font-size:20px">{pct(jour_pct)} <span style="font-size:14px">({eur(jour_eur)})</span></div></td>
<td style="padding-right:28px"><div style="color:#777;font-size:12px">Latent net de frais</div><div style="font-size:20px">{pct(latent_pct)} <span style="font-size:14px">({eur(latent)})</span></div></td>
</tr></table>
<p style="margin:0 0 14px;font-size:13px;color:#444">Gain total net depuis le début : <b>{eur(rs['gain_total_net'])}</b>
(réalisé {eur(rs['realise_net'])} · dividendes {eur(rs['dividendes'])} · latent {eur(latent)}) ·
frais payés {eur(rs['frais_payes'])}</p>
{note_err}{note_retard}
<h3 style="margin:8px 0">Signaux</h3>{bloc_alertes}
<h3 style="margin:22px 0 8px">Toutes les lignes</h3>
<div style="overflow-x:auto"><table style="border-collapse:collapse;font-size:12px">
<tr style="background:#f5f5f5"><th style="{tdl}">Ligne</th><th style="{td}">Cours</th><th style="{td}">Jour</th>
<th style="{td}">Net vs PRU</th><th style="{td}">Moy.<br>1 sem.</th><th style="{td}">Moy.<br>1 mois</th><th style="{td}">Moy.<br>3 mois</th>
<th style="{tdl}">Tendance</th><th style="{tdl}">Signal</th></tr>{lignes_html}</table></div>
<p style="color:#888;font-size:11px;margin-top:20px">Tendance : court terme = moyenne 1 semaine vs 1 mois ;
fond = cours vs moyenne 200 jours. Signaux issus de règles techniques simples, cours Yahoo Finance.
Ce n'est pas un conseil en investissement.</p></div>"""
    return sujet, corps


# ------------------------------------------------------------------ Envoi
def config_smtp() -> dict | None:
    c = {k: os.environ.get(k, "").strip() for k in
         ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM", "MAIL_TO")}
    if not (c["SMTP_HOST"] and c["MAIL_TO"]) or "exemple" in c["SMTP_HOST"]:
        return None
    c["SMTP_PORT"] = int(c["SMTP_PORT"] or 587)
    c["MAIL_FROM"] = c["MAIL_FROM"] or c["SMTP_USER"]
    return c


def envoyer(sujet: str, corps: str, c: dict) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = sujet, c["MAIL_FROM"], c["MAIL_TO"]
    msg.set_content("Ce rapport est au format HTML.")
    msg.add_alternative(corps, subtype="html")
    ctx = ssl.create_default_context()
    if c["SMTP_PORT"] == 465:
        with smtplib.SMTP_SSL(c["SMTP_HOST"], 465, context=ctx, timeout=30) as s:
            if c["SMTP_USER"]:
                s.login(c["SMTP_USER"], c["SMTP_PASSWORD"])
            s.send_message(msg)
    else:
        with smtplib.SMTP(c["SMTP_HOST"], c["SMTP_PORT"], timeout=30) as s:
            s.starttls(context=ctx)
            if c["SMTP_USER"]:
                s.login(c["SMTP_USER"], c["SMTP_PASSWORD"])
            s.send_message(msg)


def executer(histo=None) -> str:
    """Calcule et envoie le rapport. Retourne un message de statut."""
    c = config_smtp()
    if c is None:
        return "SMTP non configuré : remplis rapport.env puis redémarre le projet."
    ops = data.charger_operations()
    if ops.empty:
        return "Aucune opération saisie : rien à envoyer."
    an = analyse.analyser(ops, data.charger_config(), histo)
    if an.positions.empty:
        return "Aucune ligne détenue ou aucun cours récupéré : " + " ; ".join(an.erreurs)
    precedents = json.loads(ETAT.read_text()) if ETAT.exists() else {}
    sujet, corps = construire(an, precedents)
    envoyer(sujet, corps, c)
    ETAT.write_text(json.dumps(dict(zip(an.positions["Ticker"], an.positions["Signal"])), ensure_ascii=False))
    return f"Rapport envoyé à {c['MAIL_TO']}."


# ------------------------------------------------------------------ tâches de fond
ETAT_ALERTES = data.DATA_DIR / "alertes.json"
ETAT_PLANIF = data.DATA_DIR / "planificateur.json"
DEMANDES = data.DATA_DIR / "demandes.json"      # déposées par l'appli, traitées ici (l'appli n'a aucun secret)
DOSSIER_IMPORT = data.DATA_DIR / "import"
JOURNAL_IMPORT = data.DATA_DIR / "import" / "journal.json"
SEANCE = ((9, 15), (17, 45))          # surveillance des signaux pendant la séance Euronext (+ marge)
INTERVALLE_ALERTES_MIN = int(os.environ.get("ALERTES_INTERVALLE_MIN", "30"))


def _lire(f, defaut):
    try:
        return json.loads(f.read_text())
    except Exception:
        return defaut


def _ecrire(f, valeur) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(valeur, ensure_ascii=False, indent=1, default=str))


def verifier_alertes(histo=None, envoyer_notif=None) -> list[dict]:
    """Compare les signaux du moment aux derniers notifiés ; envoie une notification par changement."""
    import notifications

    envoyer_notif = envoyer_notif or notifications.envoyer
    ops = data.charger_operations()
    if ops.empty:
        return []
    an = analyse.analyser(ops, data.charger_config(), histo)
    if an.positions.empty:
        return []
    precedents = _lire(ETAT_ALERTES, None)
    actuels = dict(zip(an.positions["Ticker"], an.positions["Signal"]))
    if precedents is None:          # premier passage : on mémorise sans alerter
        _ecrire(ETAT_ALERTES, actuels)
        return []
    alertes = notifications.alertes_signaux(an.positions, precedents)
    for a in alertes:
        envoyer_notif(a["titre"], a["message"], a["niveau"], a["tag"])
    _ecrire(ETAT_ALERTES, actuels)
    return alertes


def importer_depot(envoyer_notif=None) -> list[dict]:
    """Importe les fichiers déposés dans data/import et prévient (Home Assistant) du résultat."""
    import importation
    import notifications

    rapports = importation.importer_dossier(DOSSIER_IMPORT, data.charger_operations, data.sauver_operations,
                                            data.charger_config, data.sauver_config)
    if rapports:
        _ecrire(JOURNAL_IMPORT, (rapports + _lire(JOURNAL_IMPORT, []))[:50])
        envoyer_notif = envoyer_notif or (notifications.envoyer if notifications.configure() else None)
        for r in rapports:
            print(f"Import {r['fichier']} : {importation.resume_import(r)}", flush=True)
            if envoyer_notif:
                envoyer_notif("PEA · import", importation.resume_import(r),
                              "important" if "erreur" in r else "info", "pea-import")
    return rapports


def tick(maintenant: datetime, etat: dict, histo=None) -> dict:
    """Un passage du planificateur. `etat` garde les dernières exécutions (persisté entre redémarrages)."""
    import notifications

    etat = dict(etat)
    jour = maintenant.date().isoformat()
    bourse = jour_de_bourse(maintenant.date())
    etat["vu"] = maintenant.isoformat()
    etat["mail_configure"] = config_smtp() is not None
    etat["mail_destinataire"] = (config_smtp() or {}).get("MAIL_TO", "")
    etat["notif_mode"] = notifications.mode()
    etat["rapport_heure"] = os.environ.get("RAPPORT_HEURE", "18:00")
    etat["alertes_intervalle"] = INTERVALLE_ALERTES_MIN

    # 0. demandes faites depuis l'appli (test de notification, rapport immédiat)
    demandes = _lire(DEMANDES, {})
    if demandes:
        DEMANDES.unlink(missing_ok=True)
        resultats = etat.get("resultats", {})
        if "test_notification" in demandes:
            try:
                notifications.envoyer("PEA · test", "Les notifications du PEA fonctionnent.", "info", "pea-test")
                resultats["test_notification"] = f"{maintenant:%d/%m %H:%M} : notification envoyée"
            except Exception as e:
                resultats["test_notification"] = f"{maintenant:%d/%m %H:%M} : échec ({e})"
        if "rapport" in demandes:
            try:
                resultats["rapport"] = f"{maintenant:%d/%m %H:%M} : {executer(histo)}"
            except Exception as e:
                resultats["rapport"] = f"{maintenant:%d/%m %H:%M} : échec ({e})"
        etat["resultats"] = resultats

    # 1. dossier d'import (tous les jours, toutes les 5 minutes)
    dernier_import = etat.get("import")
    if dernier_import is None or (maintenant - datetime.fromisoformat(dernier_import)).total_seconds() >= 300:
        try:
            importer_depot()
        except Exception as e:
            print(f"Import automatique : {e}", flush=True)
        etat["import"] = maintenant.isoformat()

    # 2. alertes pendant la séance
    if bourse and notifications.configure():
        debut, fin = (maintenant.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in SEANCE)
        dernier = etat.get("alertes")
        echu = dernier is None or (maintenant - datetime.fromisoformat(dernier)).total_seconds() >= INTERVALLE_ALERTES_MIN * 60
        if debut <= maintenant <= fin and echu:
            try:
                for a in verifier_alertes(histo):
                    print(f"Alerte envoyée : {a['titre']}", flush=True)
                etat["alertes"] = maintenant.isoformat()
            except Exception as e:
                print(f"Alertes : {e}", flush=True)

    # 3. rapport mail, une fois par jour de bourse
    h, m = map(int, os.environ.get("RAPPORT_HEURE", "18:00").split(":"))
    heure = maintenant.replace(hour=h, minute=m, second=0, microsecond=0)
    if bourse and maintenant >= heure and etat.get("rapport") != jour:
        try:
            print(executer(histo), flush=True)
            etat["rapport"] = jour
        except Exception as e:
            print(f"Échec du rapport : {e}", flush=True)
    return etat


def demander(action: str) -> None:
    """Appelé par l'appli : enregistre une demande que pea-rapport exécutera à son prochain passage."""
    d = _lire(DEMANDES, {})
    d[action] = datetime.now(PARIS).isoformat()
    _ecrire(DEMANDES, d)


def planificateur(pas_s: int = 60) -> None:
    import notifications

    DOSSIER_IMPORT.mkdir(parents=True, exist_ok=True)
    print(f"Planificateur démarré. Rapport mail à {os.environ.get('RAPPORT_HEURE', '18:00')} les jours de bourse ; "
          f"alertes Home Assistant {'actives' if notifications.configure() else 'non configurées'} ; "
          f"import automatique depuis {DOSSIER_IMPORT}.", flush=True)
    while True:
        etat = tick(datetime.now(PARIS), _lire(ETAT_PLANIF, {}))
        _ecrire(ETAT_PLANIF, etat)
        time.sleep(pas_s)


if __name__ == "__main__":
    if "--maintenant" in sys.argv:
        print(executer())
    elif "--alertes" in sys.argv:
        print(verifier_alertes())
    else:
        planificateur()

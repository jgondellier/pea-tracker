"""Suivi du PEA : ancienneté, plafond de versements, estimation nette d'un retrait.

Règles en vigueur (vérifiées en décembre 2026) :
  - plafond des versements : 150 000 € (PEA classique) ;
  - avant 5 ans : un retrait clôture le plan ; gain imposé à 12,8 % (impôt sur le revenu, PFU)
    + 18,6 % de prélèvements sociaux = 31,4 % ;
  - à partir de 5 ans : gain exonéré d'impôt sur le revenu, seuls les prélèvements sociaux
    (18,6 % depuis le 1er janvier 2026, 17,2 % avant) restent dus ; retrait partiel possible
    sans clôture, et versements toujours possibles ensuite ;
  - la part de gain d'un retrait partiel est proportionnelle : gain total × retrait / valeur du plan.
Hors cas particuliers (PEA ouverts avant 2018 et taux historiques, rente viagère, barème de l'IR
sur option) : cette estimation ne remplace pas un conseil fiscal.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

PLAFOND = 150_000
TAUX_PS = 0.186
TAUX_IR_AVANT_5_ANS = 0.128


@dataclass
class EtatPEA:
    ouverture: pd.Timestamp
    cinq_ans: pd.Timestamp
    jours_restants: int
    versements: float
    versements_estimes: bool        # True si aucun VERSEMENT saisi : estimation à partir des achats
    valeur: float                   # titres (nets des frais de vente estimés) + espèces
    gain: float                     # valeur − versements


def etat(an, ouverture=None, aujourd_hui=None) -> EtatPEA:
    jr, rs = an.journal, an.resume
    aujourd_hui = pd.Timestamp(aujourd_hui or pd.Timestamp.today()).normalize()
    premier = min((f["date"] for f in jr.flux), default=aujourd_hui)
    ouverture = pd.Timestamp(ouverture) if ouverture else pd.Timestamp(premier)
    cinq = ouverture + pd.DateOffset(years=5)
    titres = rs["valeur_titres"] - rs["frais_vente_estimes"]
    if jr.a_des_versements:
        versements = rs["capital_apporte"]
        valeur = titres + rs["especes"]
        estime = False
    else:
        # sans versements saisis : on suppose que tout l'argent versé a servi aux achats et que les
        # ventes et dividendes ont été réinvestis (espèces ≈ 0)
        versements = -(jr.total("achat_titres") + jr.total("courtage_achat") + jr.total("ttf")
                       + jr.total("vente_titres") + jr.total("courtage_vente") + jr.total("dividende")
                       + jr.total("autres_frais"))
        valeur = titres
        estime = True
    return EtatPEA(ouverture, cinq, max(0, (cinq - aujourd_hui).days), versements, estime, valeur,
                   valeur - versements)


def retrait(e: EtatPEA, montant: float, date=None) -> dict:
    """Impôts et net perçu pour un retrait de `montant` € à `date` (aujourd'hui par défaut)."""
    date = pd.Timestamp(date or pd.Timestamp.today()).normalize()
    montant = min(montant, max(e.valeur, 0))
    apres_5_ans = date >= e.cinq_ans
    part_gain = max(e.gain, 0) * (montant / e.valeur) if e.valeur > 0 else 0.0
    ps = part_gain * TAUX_PS
    ir = 0.0 if apres_5_ans else part_gain * TAUX_IR_AVANT_5_ANS
    return {"montant": montant, "apres_5_ans": apres_5_ans, "cloture": not apres_5_ans,
            "part_gain": part_gain, "prelevements_sociaux": ps, "impot_revenu": ir,
            "net": montant - ps - ir, "taux_effectif": (ps + ir) / montant * 100 if montant else 0.0}

"""Import d'un export Fortuneo réel (reproduit à partir d'une capture, décembre 2026)."""
import io

import pandas as pd
import pytest

import analyse
import data
import importation as im
import journal

ENTETE = ["libellé", "Opération", "Place", "Date", "Qté", "Prix d'exé", "Montant brut", "Courtage/Prélèvement",
          "Montant net", "Devise"]
BNP, ISH, BOU, ENG = "BNP PARIBAS ACT.A", "iShares MSCI World Swap PEA UCITS ETF - EUR ACC", "BOUYGUES", "ENGIE"
AMU, PER, BV = "AMUNDI PEA MONDE (MSCI World) UCITS ETF - Acc EUR ACC", "PERNOD RICARD", "BUREAU VERITAS"
OST = "OST de création de coupons - Détachement coupon optionnel"
ENC, TAXE, ACH, VTE = "Encaissement coupons intérêt/dividende", "TAXE TRANSAC FINAN", "Achat Comptant", "Vente comptant"
LIGNES = [
    (BNP, ACH, "11/12/2026", 3, 90.3, -270.9, 0, -270.9), (BNP, TAXE, "11/12/2026", 3, 0, -1.08, 0, -1.08),
    (ISH, ACH, "09/11/2026", 47, 6.928, -325.62, 0, -325.62),
    (BOU, ACH, "01/10/2026", 8, 41.1, -328.8, 0, -328.8), (BOU, TAXE, "01/10/2026", 8, 0, -1.32, 0, -1.32),
    (BNP, ENC, "28/09/2026", 14, 0, 45.22, 0, 45.22), (BNP, OST, "24/09/2026", 14, 0, 45.22, 0, 45.22),
    (ENG, ACH, "24/08/2026", 29, 25.25, -732.25, -2.56, -734.81), (ENG, TAXE, "24/08/2026", 29, 0, -2.93, 0, -2.93),
    (AMU, ACH, "24/08/2026", 50, 6.122, -306.1, -1.07, -307.17),
    (PER, VTE, "21/08/2026", 9, 68.78, 619.02, -2.17, 616.85), (BV, VTE, "21/08/2026", 2, 27.44, 54.88, 0, 54.88),
    (PER, ENC, "24/07/2026", 9, 0, 21.15, 0, 21.15), (PER, OST, "22/07/2026", 9, 0, 21.15, 0, 21.15),
    (BV, ENC, "28/05/2026", 2, 0, 1.84, 0, 1.84), (BV, OST, "26/05/2026", 2, 0, 1.84, 0, 1.84),
    (BNP, ENC, "20/05/2026", 14, 0, 35.98, 0, 35.98), (BNP, OST, "18/05/2026", 14, 0, 35.98, 0, 35.98),
    (PER, ACH, "02/04/2026", 4, 63.7, -254.8, 0, -254.8), (PER, ACH, "02/04/2026", 5, 63.7, -318.5, -1.11, -319.61),
    (PER, TAXE, "02/04/2026", 9, 0, -2.29, 0, -2.29),
    (BV, ACH, "31/03/2026", 2, 25.46, -50.92, 0, -50.92), (BV, TAXE, "31/03/2026", 2, 0, -0.2, 0, -0.2),
    (BNP, ACH, "30/10/2025", 14, 67.0, -938.0, 0, -938.0), (BNP, TAXE, "30/10/2025", 14, 0, -3.75, 0, -3.75),
]


def export_fortuneo(fmt: str) -> tuple[bytes, str]:
    df = pd.DataFrame([(l, o, "Euronext Paris", d, q, p, b, c, n, "EUR") for l, o, d, q, p, b, c, n in LIGNES],
                      columns=ENTETE)
    if fmt == "xlsx":
        buf = io.BytesIO()
        df.to_excel(buf, index=False)
        return buf.getvalue(), "export.xlsx"
    return df.to_csv(index=False, sep=";").encode("cp1252"), "export.csv"


@pytest.fixture(params=["xlsx", "csv"])
def prepare(request):
    contenu, nom = export_fortuneo(request.param)
    brut = im.lire(contenu, nom)
    cols = im.deviner_colonnes(list(brut.columns))
    return brut, cols, im.preparer(brut, cols, {}, pd.DataFrame(columns=journal.COLONNES))


def test_colonnes_reconnues(prepare):
    _, cols, _ = prepare
    assert cols["valeur"] == "libellé" and cols["operation"] == "Opération" and cols["date"] == "Date"
    assert cols["quantite"] == "Qté" and cols["prix"] == "Prix d'exé" and cols["courtage"] == "Courtage/Prélèvement"
    assert cols["brut"] == "Montant brut" and cols["net"] == "Montant net"


def test_operations_et_frais(prepare):
    _, _, ops = prepare
    ok = ops[ops["statut"] == "OK"]
    assert len(ok) == 15                                # 25 lignes − 4 OST − 6 lignes de TTF rattachées
    assert (ops["statut"] == "Ignorée").sum() == 4
    assert set(ok["ticker"]) == {"BNP.PA", "WPEA.PA", "EN.PA", "ENGI.PA", "DCAM.PA", "RI.PA", "BVI.PA"}
    per = ok[(ok["ticker"] == "RI.PA") & (ok["type"] == "ACHAT")].sort_values("quantite")
    assert list(per["ttf"]) == [1.02, 1.27]             # 2,29 € répartis 4/9 – 5/9
    assert ok[(ok["ticker"] == "ENGI.PA")].iloc[0][["courtage", "ttf"]].tolist() == [2.56, 2.93]


def test_resultats_calcules_a_la_main(prepare):
    _, _, ops = prepare
    j = journal.calculer(im.a_importer(ops))
    assert j.erreurs == []
    ventes = {v["Ticker"]: v["Plus-value nette"] for v in j.ventes}
    assert ventes["RI.PA"] == pytest.approx(616.85 - (254.8 + 318.5 + 1.11 + 2.29))   # 40,15 €
    assert ventes["BVI.PA"] == pytest.approx(54.88 - 51.12)                           # 3,76 €
    assert j.total("dividende") == pytest.approx(45.22 + 21.15 + 1.84 + 35.98)       # OST non comptées
    bnp = j.positions["BNP.PA"]
    assert bnp.quantite == 17 and bnp.cout_total == pytest.approx(938 + 3.75 + 270.9 + 1.08)
    assert j.positions["RI.PA"].quantite == 0


def test_reimport_sans_doublons(prepare):
    brut, cols, ops = prepare
    deja = im.a_importer(ops)
    second = im.preparer(brut, cols, {}, deja)
    assert (second["statut"] == "OK").sum() == 0 and (second["statut"] == "Doublon").sum() == 15
    # un export plus récent avec une ligne en plus : seule la nouvelle passe
    plus = pd.concat([brut.iloc[:0], brut], ignore_index=True)
    nouvelle = brut.iloc[[0]].copy()
    nouvelle.iloc[0, 3] = "12/12/2026"
    troisieme = im.preparer(pd.concat([nouvelle, plus], ignore_index=True), cols, {}, deja)
    assert (troisieme["statut"] == "OK").sum() == 1


def test_analyse_complete(prepare):
    import fixtures
    _, _, ops = prepare
    cfg = data.CONFIG_DEFAUT | {"formule": "Starter"}
    an = analyse.analyser(im.a_importer(ops), cfg, fixtures.faux_historique)
    assert an.resume["realise_net"] == pytest.approx(40.15 + 3.76)
    assert set(an.positions["Ticker"]) == {"BNP.PA", "WPEA.PA", "EN.PA", "ENGI.PA", "DCAM.PA"}


def test_tickers_ttf_detectes(prepare):
    _, _, ops = prepare
    assert im.tickers_avec_ttf(ops) == {"BNP.PA", "EN.PA", "ENGI.PA", "RI.PA", "BVI.PA"}


def test_libelles():
    assert im.type_depuis_libelle("Rachat partiel") == "RETRAIT"
    assert im.type_depuis_libelle(OST) == "IGNORER"
    assert im.type_depuis_libelle(ENC) == "DIVIDENDE"
    assert im.type_depuis_libelle(TAXE) == "TTF"
    assert im.nombre("-1 234,56 €") == -1234.56 and im.nombre("1,234.56") == 1234.56


def test_encodages_et_csv_de_l_appli():
    contenu, _ = export_fortuneo("csv")                     # Windows-1252, comme le vrai export
    texte = contenu.decode("cp1252")
    for donnees in (contenu, texte.encode("utf-16"), texte.encode("utf-8")):
        brut = im.lire(donnees, "export.csv")
        assert len(im.a_importer(im.preparer(brut, im.deviner_colonnes(list(brut.columns)), {},
                                             pd.DataFrame(columns=journal.COLONNES)))) == 15


def test_reimport_du_csv_exporte_par_l_appli():
    import fixtures
    ops = journal.normaliser(fixtures.operations_demo())
    csv = ops.assign(date=ops["date"].dt.strftime("%Y-%m-%d")).to_csv(index=False).encode()
    brut = im.lire(csv, "operations.csv")
    prep = im.preparer(brut, im.deviner_colonnes(list(brut.columns)), {}, pd.DataFrame(columns=journal.COLONNES))
    relu = journal.normaliser(im.a_importer(prep))
    assert len(relu) == len(ops)
    assert journal.calculer(relu).total("pv_realisee_nette") == pytest.approx(
        journal.calculer(ops).total("pv_realisee_nette"))

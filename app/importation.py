"""Import d'un historique d'opérations exporté par le courtier (Fortuneo ou autre), en CSV ou Excel.

Le format exact de l'export n'étant pas documenté, l'import :
  1. trouve la ligne d'en-tête et devine le rôle de chaque colonne (modifiable dans l'interface) ;
  2. déduit le type d'opération du libellé (achat, vente, dividende, TTF, frais, versement…) ;
  3. complète ce qui manque (cours = brut / quantité, frais = net − brut…) ;
  4. rattache les lignes de TTF séparées à l'achat correspondant ;
  5. écarte ce qui est déjà dans le journal (réimport sans doublons).
"""
from __future__ import annotations

import io
import re
import unicodedata

import pandas as pd

import journal

ROLES = {
    "date": "Date de l'opération",
    "operation": "Type / libellé de l'opération",
    "valeur": "Nom de la valeur",
    "isin": "Code ISIN",
    "ticker": "Ticker",
    "quantite": "Quantité",
    "prix": "Cours / prix unitaire",
    "brut": "Montant brut",
    "courtage": "Frais / courtage",
    "ttf": "TTF / taxe",
    "net": "Montant net",
}

# mots-clés par rôle, du plus précis au plus vague
MOTS = {
    "date": ["date operation", "date d operation", "date execution", "date d execution", "date de l operation",
             "date", "date valeur", "date de valeur"],
    "operation": ["operation", "type operation", "nature operation", "type", "nature", "sens", "libelle operation",
                  "libelle"],
    "valeur": ["libelle valeur", "valeur", "titre", "instrument", "nom", "produit", "support", "designation",
               "libelle"],
    "isin": ["code isin", "isin"],
    "ticker": ["ticker", "mnemonique", "symbole", "code valeur"],
    "quantite": ["quantite", "qte", "nombre de titres", "nombre", "qty"],
    "prix": ["cours d execution", "cours execution", "prix unitaire", "cours", "prix", "pu"],
    "brut": ["montant brut", "brut", "montant hors frais"],
    "courtage": ["frais de courtage", "courtage", "commission", "frais"],
    "ttf": ["taxe sur les transactions financieres", "ttf", "taxe"],
    "net": ["montant net", "net", "montant", "montant en eur", "montant eur"],
}

TYPES_LIBELLE = [  # (débuts de mots cherchés dans le libellé normalisé, type) — l'ordre compte
    (["ost", "detachement", "creation de coupons"], "IGNORER"),   # annonce du coupon, doublon de l'encaissement
    (["taxe sur les transactions", "taxe transac", "ttf", "taxe financiere"], "TTF"),
    (["droits de garde", "frais de tenue", "cotisation", "frais divers"], "FRAIS"),
    (["retrait", "virement emis", "rachat"], "RETRAIT"),
    (["vente", "cession", "vte", "sell"], "VENTE"),
    (["achat", "souscription", "ach", "buy"], "ACHAT"),
    (["dividende", "coupon", "revenu", "acompte", "distribution", "div"], "DIVIDENDE"),
    (["versement", "virement recu", "apport", "remise", "depot"], "VERSEMENT"),
    (["frais", "commission"], "FRAIS"),
]
MOTS_OPERATION = r"\b(achat|vente|comptant|cession|souscription|dividende|coupon|revenu|acompte|sur|valeur|" \
                 r"titres?|ach|vte|div|ttf|srd|ordre|execution|net|brut|du|de|la|le|les|en|eur)\b"


def normaliser_texte(s) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def nombre(x) -> float | None:
    """Lit « 1 234,56 », « -1.234,56 € », « (12,30) », « 1,234.56 »…"""
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace(" ", "").replace(" ", "").replace(" ", "").replace("€", "").replace("EUR", "")
    if not s or s in ("-", "—"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


# ------------------------------------------------------------------ lecture du fichier
def _lire_brut(contenu: bytes, nom: str) -> pd.DataFrame:
    """Lit le fichier sans en-tête (toutes les cellules en texte)."""
    ext = nom.lower().rsplit(".", 1)[-1]
    if ext in ("xlsx", "xlsm", "xls"):
        return pd.read_excel(io.BytesIO(contenu), header=None, dtype=str,
                             engine="openpyxl" if ext != "xls" else "xlrd")
    if contenu[:2] in (b"\xff\xfe", b"\xfe\xff"):   # « Texte Unicode » d'Excel
        contenu = contenu.decode("utf-16").encode("utf-8")
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            texte = contenu.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    lignes = [l for l in texte.splitlines() if l.strip()]
    echantillon = "\n".join(lignes[:30])
    sep = max([";", "\t", ",", "|"], key=lambda c: echantillon.count(c))
    largeur = max(l.count(sep) for l in lignes[:200]) + 1
    return pd.read_csv(io.StringIO("\n".join(lignes)), sep=sep, header=None, dtype=str, names=range(largeur),
                       engine="python", quotechar='"', on_bad_lines="skip")


def _score_entete(cellules) -> int:
    noms = [normaliser_texte(c) for c in cellules if isinstance(c, str) and c.strip()]
    return sum(any(n == m or (len(m) > 3 and m in n) for mots in MOTS.values() for m in mots) for n in noms)


def lire(contenu: bytes, nom: str) -> pd.DataFrame:
    """Retourne le tableau avec sa vraie ligne d'en-tête (les lignes de titre au-dessus sont ignorées)."""
    brut = _lire_brut(contenu, nom).dropna(how="all")
    if brut.empty:
        raise ValueError("Fichier vide.")
    scores = [(_score_entete(brut.iloc[i].tolist()), i) for i in range(min(30, len(brut)))]
    meilleur, i = max(scores, key=lambda x: (x[0], -x[1]))
    if meilleur < 2:
        raise ValueError("Impossible de trouver la ligne d'en-tête (date, libellé, quantité…).")
    entete = [str(c).strip() if isinstance(c, str) and c.strip() else f"Colonne {k + 1}"
              for k, c in enumerate(brut.iloc[i].tolist())]
    vus: dict[str, int] = {}
    for k, c in enumerate(entete):
        vus[c] = vus.get(c, 0) + 1
        if vus[c] > 1:
            entete[k] = f"{c} ({vus[c]})"
    df = brut.iloc[i + 1:].copy()
    df.columns = entete
    df = df.dropna(how="all").dropna(axis=1, how="all")
    return df.reset_index(drop=True)


def deviner_colonnes(colonnes: list[str]) -> dict[str, str | None]:
    """Associe chaque rôle à la colonne la plus probable (chaque colonne sert au plus une fois)."""
    candidats = []
    for role, mots in MOTS.items():
        for c in colonnes:
            n = normaliser_texte(c)
            if role != "date" and n.startswith("date"):
                continue   # « Date valeur » n'est pas le nom de la valeur
            for rang, m in enumerate(mots):
                if n == m:
                    candidats.append((100 - rang, role, c))
                elif len(m) > 3 and (m in n.split() or m in n):
                    candidats.append((50 - rang - len(n) / 100, role, c))
    choix: dict[str, str | None] = {r: None for r in ROLES}
    prises: set[str] = set()
    for _, role, c in sorted(candidats, reverse=True):
        if choix[role] is None and c not in prises:
            choix[role], _ = c, prises.add(c)
    return choix


# ------------------------------------------------------------------ conversion
def type_depuis_libelle(libelle: str) -> str | None:
    n = normaliser_texte(libelle)
    for mots, t in TYPES_LIBELLE:
        if any(re.search(rf"\b{re.escape(m)}", n) for m in mots):
            return t
    return None


def nom_depuis_libelle(libelle: str) -> str:
    """« ACHAT COMPTANT TOTALENERGIES SE » → « TOTALENERGIES SE »."""
    texte = re.sub(r"\b[A-Z]{2}[A-Z0-9]{9}\d\b", " ", str(libelle))
    texte = re.sub(r"\d+([.,]\d+)?", " ", texte)
    texte = re.sub(MOTS_OPERATION, " ", texte, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", texte).strip(" -:/")


def convertir(df: pd.DataFrame, colonnes: dict[str, str | None], isin_tickers: dict[str, str]) -> pd.DataFrame:
    """Transforme l'export en opérations du journal. Colonne « statut » : OK, À compléter ou Ignorée."""
    def col(role, ligne):
        c = colonnes.get(role)
        return ligne.get(c) if c else None

    lignes, taxes = [], []
    for _, l in df.iterrows():
        libelle = str(col("operation", l) or "")
        valeur = str(col("valeur", l) or "").strip()
        if valeur.lower() == "nan":
            valeur = ""
        texte_type = libelle if libelle.strip() else valeur
        if not valeur and libelle.strip():
            valeur = nom_depuis_libelle(libelle)
        t = type_depuis_libelle(texte_type) or type_depuis_libelle(valeur)
        date = journal.lire_dates(pd.Series([col("date", l)])).iloc[0]
        q, p = nombre(col("quantite", l)), nombre(col("prix", l))
        brut, net = nombre(col("brut", l)), nombre(col("net", l))
        court, ttf = nombre(col("courtage", l)), nombre(col("ttf", l))
        isin = str(col("isin", l) or "").strip().upper()
        isin = isin if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin) else ""
        if not isin:  # ISIN parfois dans le libellé
            m = re.search(r"\b([A-Z]{2}[A-Z0-9]{9}\d)\b", f"{libelle} {valeur}".upper())
            isin = m.group(1) if m else ""
        ticker = str(col("ticker", l) or "").strip().upper()
        if ticker in ("", "NAN"):
            ticker = isin_tickers.get(isin, "") or isin_tickers.get(valeur, "") or (ticker_connu(valeur) or "")

        base = {"date": date, "type": t, "ticker": ticker, "nom": valeur, "isin": isin, "quantite": 0.0,
                "prix": 0.0, "courtage": 0.0, "ttf": 0.0, "montant": 0.0, "note": f"Import : {libelle.strip()}"[:120],
                "statut": "OK", "raison": ""}
        if pd.isna(date):
            lignes.append(base | {"statut": "Ignorée", "raison": "date illisible"})
            continue
        if t is None:
            lignes.append(base | {"statut": "Ignorée", "raison": f"type non reconnu « {texte_type[:40]} »"})
            continue
        if t == "IGNORER":
            lignes.append(base | {"type": None, "statut": "Ignorée",
                                  "raison": "détachement de coupon : le dividende est compté à l'encaissement"})
            continue

        if t in ("ACHAT", "VENTE"):
            q = abs(q or 0)
            brut_abs = abs(brut) if brut is not None else (q * abs(p) if q and p else None)
            p = abs(p) if p else (brut_abs / q if q and brut_abs else 0.0)
            court = abs(court) if court is not None else None
            ttf = abs(ttf) if ttf is not None else 0.0
            if net is not None and brut_abs is not None:
                ecart = abs(net) - brut_abs if t == "ACHAT" else brut_abs - abs(net)
                if court is None:
                    court = max(0.0, round(ecart - (ttf if t == "ACHAT" else 0.0), 2))
                elif t == "ACHAT" and not ttf and colonnes.get("ttf") is None and ecart - court > 0.005:
                    ttf = round(ecart - court, 2)   # TTF incluse dans le net sans colonne dédiée
            base |= {"quantite": q, "prix": p, "courtage": court or 0.0, "ttf": ttf if t == "ACHAT" else 0.0}
            if not q or not p:
                base |= {"statut": "À compléter", "raison": "quantité ou cours manquant"}
        elif t == "TTF":
            montant = abs(ttf if ttf is not None else (net if net is not None else (brut or 0)))
            taxes.append({"date": date, "isin": isin, "nom": valeur, "montant": montant, "ticker": ticker})
            continue
        else:
            montant = net if net is not None else brut
            base["montant"] = abs(montant or 0.0)
            if not base["montant"]:
                base |= {"statut": "Ignorée", "raison": "montant nul ou manquant"}
        if t in ("ACHAT", "VENTE", "DIVIDENDE") and not base["ticker"] and base["statut"] == "OK":
            base |= {"statut": "À compléter", "raison": "ticker à renseigner"}
        lignes.append(base)

    ops = pd.DataFrame(lignes)
    # TTF sur une ligne séparée : rattachée à l'achat du même jour sur la même valeur
    for tx in taxes:
        cible = pd.Series(False, index=ops.index) if ops.empty else (
            (ops["type"] == "ACHAT") & (ops["date"] == tx["date"]) &
            (((ops["isin"] == tx["isin"]) & (tx["isin"] != "")) | ((ops["nom"] == tx["nom"]) & (tx["nom"] != ""))))
        if cible.any():   # plusieurs achats le même jour : TTF répartie selon les quantités
            q = ops.loc[cible, "quantite"]
            parts = (q / q.sum() if q.sum() else pd.Series(1 / len(q), index=q.index)) * tx["montant"]
            parts = parts.round(2)
            parts.iloc[-1] = round(tx["montant"] - parts.iloc[:-1].sum(), 2)
            ops.loc[cible, "ttf"] = ops.loc[cible, "ttf"] + parts
        else:
            ops = pd.concat([ops, pd.DataFrame([{
                "date": tx["date"], "type": "FRAIS", "ticker": "", "nom": tx["nom"], "isin": tx["isin"],
                "quantite": 0.0, "prix": 0.0, "courtage": 0.0, "ttf": 0.0, "montant": tx["montant"],
                "note": "Import : TTF sans achat correspondant", "statut": "OK", "raison": ""}])], ignore_index=True)
    if ops.empty:
        return pd.DataFrame(columns=list(journal.COLONNES) + ["isin", "statut", "raison"])
    return ops.sort_values("date", kind="stable").reset_index(drop=True)


# ------------------------------------------------------------------ doublons
def cle(op) -> tuple:
    d = pd.Timestamp(op["date"]).strftime("%Y-%m-%d") if pd.notna(op["date"]) else ""
    if op["type"] in ("ACHAT", "VENTE"):
        return (d, op["type"], str(op.get("ticker") or "").upper(), round(float(op["quantite"] or 0), 4),
                round(float(op["prix"] or 0), 2))
    return (d, op["type"], str(op.get("ticker") or "").upper(), round(float(op["montant"] or 0), 2))


def marquer_doublons(nouvelles: pd.DataFrame, existantes: pd.DataFrame) -> pd.DataFrame:
    """Passe en « Doublon » les opérations déjà présentes dans le journal (ou deux fois dans le fichier).

    Deux opérations identiques le même jour (même quantité, même cours) restent possibles :
    on compare des comptes, pas de simples présences.
    """
    out = nouvelles.copy()
    deja: dict[tuple, int] = {}
    for _, o in journal.normaliser(existantes).iterrows():
        k = cle(o)
        deja[k] = deja.get(k, 0) + 1
    for i, o in out.iterrows():
        if o["statut"] == "Ignorée":
            continue
        k = cle(o)
        if deja.get(k, 0) > 0:
            deja[k] -= 1
            out.at[i, "statut"], out.at[i, "raison"] = "Doublon", "déjà dans le journal"
    return out


# Libellés courants (tels qu'affichés par Fortuneo) → ticker Yahoo. Proposés, modifiables à l'import.
CONNUS = {
    "accor": "AC.PA", "air liquide": "AI.PA", "airbus": "AIR.PA", "arcelormittal": "MT.AS", "axa": "CS.PA",
    "bnp paribas": "BNP.PA", "bouygues": "EN.PA", "bureau veritas": "BVI.PA", "capgemini": "CAP.PA",
    "carrefour": "CA.PA", "credit agricole": "ACA.PA", "danone": "BN.PA", "dassault systemes": "DSY.PA",
    "edenred": "EDEN.PA", "engie": "ENGI.PA", "essilorluxottica": "EL.PA", "eurofins": "ERF.PA",
    "hermes": "RMS.PA", "kering": "KER.PA", "l oreal": "OR.PA", "loreal": "OR.PA", "legrand": "LR.PA",
    "lvmh": "MC.PA", "michelin": "ML.PA", "orange": "ORA.PA", "pernod ricard": "RI.PA", "publicis": "PUB.PA",
    "renault": "RNO.PA", "safran": "SAF.PA", "saint gobain": "SGO.PA", "sanofi": "SAN.PA",
    "schneider electric": "SU.PA", "societe generale": "GLE.PA", "stellantis": "STLAP.PA",
    "stmicroelectronics": "STMPA.PA", "teleperformance": "TEP.PA", "thales": "HO.PA",
    "totalenergies": "TTE.PA", "unibail": "URW.PA", "veolia": "VIE.PA", "vinci": "DG.PA", "vivendi": "VIV.PA",
    "amundi pea monde": "DCAM.PA", "ishares msci world swap pea": "WPEA.PA", "amundi msci world": "CW8.PA",
    "amundi pea s p 500": "PSP5.PA", "amundi pea nasdaq": "PUST.PA", "amundi pea emergents": "PAEEM.PA",
    "amundi pea em": "PAEEM.PA", "bnp paribas easy s p 500": "ESE.PA",
}


def ticker_connu(nom: str) -> str | None:
    """Cherche le libellé dans CONNUS (clé la plus longue d'abord : « bnp paribas easy » avant « bnp paribas »)."""
    n = normaliser_texte(nom)
    for k in sorted(CONNUS, key=len, reverse=True):
        if n == k or n.startswith(k + " "):
            return CONNUS[k]
    return None


def nom_pour_recherche(nom: str) -> str:
    """« BNP PARIBAS ACT.A » → « BNP PARIBAS » ; retire les mentions qui gênent la recherche Yahoo."""
    n = re.sub(r"\b(act\.?\s?[a-z]?|sa|se|nv|ucits|etf|eur|acc|dist|c|d)\b\.?", " ", str(nom), flags=re.IGNORECASE)
    n = re.sub(r"\(.*?\)|-", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def resoudre_isins(isins: list[str], recherche) -> dict[str, str]:
    """ISIN ou nom → ticker Yahoo, en préférant la cotation à Paris. `recherche` = data.rechercher_ticker."""
    res = {}
    for isin in isins:
        if ticker_connu(isin):
            res[isin] = ticker_connu(isin)
            continue
        try:
            trouves = recherche(isin if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin) else nom_pour_recherche(isin)) or []
        except Exception:
            trouves = []
        tickers = [t["ticker"] for t in trouves if t.get("ticker")]
        paris = [t for t in tickers if t.endswith(".PA")]
        if paris or tickers:
            res[isin] = (paris or tickers)[0]
    return res


def valider(ops: pd.DataFrame) -> pd.DataFrame:
    """Recalcule le statut des lignes importables après correction des tickers."""
    out = ops.copy()
    for i, o in out.iterrows():
        if o["statut"] in ("Ignorée", "Doublon"):
            continue
        manque = []
        if o["type"] in ("ACHAT", "VENTE", "DIVIDENDE") and not str(o.get("ticker") or "").strip():
            manque.append("ticker à renseigner")
        if o["type"] in ("ACHAT", "VENTE") and not (o["quantite"] and o["prix"]):
            manque.append("quantité ou cours manquant")
        out.at[i, "statut"] = "À compléter" if manque else "OK"
        out.at[i, "raison"] = ", ".join(manque)
    return out


def preparer(df: pd.DataFrame, colonnes: dict, isin_tickers: dict, existantes: pd.DataFrame) -> pd.DataFrame:
    """Chaîne complète : conversion → doublons → statut."""
    return valider(marquer_doublons(convertir(df, colonnes, isin_tickers), existantes))


def valeurs_sans_ticker(ops: pd.DataFrame) -> pd.DataFrame:
    """Valeurs (ISIN ou nom) à associer à un ticker Yahoo."""
    m = ops[ops["type"].isin(["ACHAT", "VENTE", "DIVIDENDE"]) & ~ops["statut"].isin(["Ignorée"])]
    m = m[m["ticker"].fillna("") == ""]
    return m.drop_duplicates(["isin", "nom"])[["isin", "nom"]].reset_index(drop=True)


def a_importer(ops: pd.DataFrame) -> pd.DataFrame:
    return ops[ops["statut"] == "OK"][journal.COLONNES].reset_index(drop=True)


def tickers_avec_ttf(ops: pd.DataFrame) -> set[str]:
    """Valeurs pour lesquelles l'export montre une TTF : à cocher dans les réglages."""
    a = ops[(ops["type"] == "ACHAT") & (ops["ttf"] > 0) & (ops["ticker"].fillna("") != "")]
    return set(a["ticker"])


# ------------------------------------------------------------------ import automatique depuis un dossier
EXTENSIONS = (".csv", ".txt", ".xlsx", ".xls")


def importer_fichier(contenu: bytes, nom: str, ops: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, dict]:
    """Importe un fichier sans intervention : colonnes devinées, tickers connus ou mémorisés.
    Retourne (opérations à ajouter, compte rendu)."""
    brut = lire(contenu, nom)
    prep = preparer(brut, deviner_colonnes(list(brut.columns)), dict(cfg.get("isin_tickers", {})), ops)
    compte = prep["statut"].value_counts().to_dict()
    a_completer = prep[prep["statut"] == "À compléter"]
    return a_importer(prep), {
        "fichier": nom, "importees": int(compte.get("OK", 0)), "doublons": int(compte.get("Doublon", 0)),
        "ignorees": int(compte.get("Ignorée", 0)), "a_completer": int(compte.get("À compléter", 0)),
        "valeurs_inconnues": sorted(set(a_completer["nom"].fillna("")) - {""}),
        "ttf": sorted(tickers_avec_ttf(prep)),
    }


def importer_dossier(dossier, charger_ops, sauver_ops, charger_cfg, sauver_cfg, maintenant=None) -> list[dict]:
    """Importe chaque fichier déposé dans `dossier`, puis le range dans traites/ (ou erreurs/).

    Les fonctions de chargement/sauvegarde sont passées en paramètre pour relire l'état le plus
    récent juste avant d'écrire (l'appli peut modifier les opérations en parallèle).
    """
    from pathlib import Path

    dossier = Path(dossier)
    if not dossier.is_dir():
        return []
    rapports = []
    horodatage = (maintenant or pd.Timestamp.now()).strftime("%Y%m%d-%H%M%S")
    for f in sorted(p for p in dossier.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS
                    and not p.name.startswith((".", "~$"))):
        try:
            ops, cfg = charger_ops(), charger_cfg()
            nouvelles, rapport = importer_fichier(f.read_bytes(), f.name, ops, cfg)
            if len(nouvelles):
                sauver_ops(pd.concat([ops, nouvelles], ignore_index=True))
            if rapport["ttf"]:
                sauver_cfg(cfg | {"ttf_tickers": sorted(set(cfg.get("ttf_tickers", [])) | set(rapport["ttf"]))})
            cible = dossier / "traites"
        except Exception as e:  # fichier illisible : on le met de côté
            rapport = {"fichier": f.name, "erreur": f"{type(e).__name__} : {e}"}
            cible = dossier / "erreurs"
        cible.mkdir(exist_ok=True)
        f.rename(cible / f"{horodatage}_{f.name}")
        rapport["date"] = horodatage
        rapports.append(rapport)
    return rapports


def resume_import(r: dict) -> str:
    if "erreur" in r:
        return f"{r['fichier']} : illisible ({r['erreur']}). Fichier rangé dans import/erreurs."
    txt = f"{r['importees']} opération(s) ajoutée(s), {r['doublons']} déjà présente(s)"
    if r["a_completer"]:
        txt += (f", {r['a_completer']} à compléter (ticker inconnu : {', '.join(r['valeurs_inconnues'][:3])}) : "
                "importe ce fichier depuis l'appli pour les associer")
    return txt + "."

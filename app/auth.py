"""Authentification de l'appli.

Deux modes, choisis par variables d'environnement (fichier app.env) :

- google : connexion par compte Google (OpenID Connect, via st.login). La double
  authentification est celle de ton compte Google. Seules les adresses de
  AUTH_ALLOWED_EMAILS sont acceptées. La session dure 30 jours.
    AUTH_MODE=google
    AUTH_REDIRECT_URI=https://pea.mondomaine.fr/oauth2callback
    AUTH_COOKIE_SECRET=<longue chaîne aléatoire>
    GOOGLE_CLIENT_ID=...    GOOGLE_CLIENT_SECRET=...
    AUTH_ALLOWED_EMAILS=moi@gmail.com

- motdepasse : mot de passe (haché en Argon2) + code à 6 chiffres d'une appli
  d'authentification (facultatif mais recommandé). Blocage après plusieurs échecs.
    AUTH_MODE=motdepasse
    AUTH_PASSWORD_HASH=b64:...   (hachage Argon2 encodé en base64)
    AUTH_TOTP_SECRET=JBSWY3DP...

Sans AUTH_MODE : aucune authentification (usage en réseau local uniquement).

`python auth.py` génère un hachage de mot de passe et un secret TOTP en ligne de commande.
"""
from __future__ import annotations

import html
import hmac
import os
import threading
import time
from dataclasses import dataclass, field

MAX_ECHECS_IP = 5            # tentatives par adresse avant blocage
BLOCAGE_IP_S = 15 * 60       # durée du blocage d'une adresse
MAX_ECHECS_GLOBAL = 20       # tentatives toutes adresses confondues…
FENETRE_GLOBALE_S = 60 * 60  # … sur une heure, avant blocage général
INACTIVITE_S = 60 * 60       # déconnexion après 1 h sans action (mode mot de passe)


def mode() -> str:
    m = os.environ.get("AUTH_MODE", "").strip().lower()
    return m if m in ("google", "motdepasse") else "aucune"


# ---------------------------------------------------------------- limitation des tentatives
def est_local(ip: str) -> bool:
    """Adresse du réseau local (ou inconnue faute de proxy) : jamais comptée dans le blocage général,
    pour qu'un attaquant extérieur ne puisse pas empêcher le propriétaire de se connecter de chez lui."""
    import ipaddress

    if ip == "local":
        return True
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_loopback or a.is_link_local


@dataclass
class Limiteur:
    echecs_ip: dict[str, list[float]] = field(default_factory=dict)
    echecs_global: list[float] = field(default_factory=list)
    verrou: threading.Lock = field(default_factory=threading.Lock)

    def bloque(self, ip: str, maintenant: float | None = None) -> int:
        """Secondes de blocage restantes pour cette adresse (0 = autorisé)."""
        t = maintenant or time.time()
        with self.verrou:
            self.echecs_global = [x for x in self.echecs_global if t - x < FENETRE_GLOBALE_S]
            if len(self.echecs_global) >= MAX_ECHECS_GLOBAL and not est_local(ip):
                return int(FENETRE_GLOBALE_S - (t - self.echecs_global[0]))
            recents = [x for x in self.echecs_ip.get(ip, []) if t - x < BLOCAGE_IP_S]
            self.echecs_ip[ip] = recents
            if len(recents) >= MAX_ECHECS_IP:
                return int(BLOCAGE_IP_S - (t - recents[0]))
            return 0

    def echec(self, ip: str, maintenant: float | None = None) -> None:
        t = maintenant or time.time()
        with self.verrou:
            self.echecs_ip.setdefault(ip, []).append(t)
            if not est_local(ip):
                self.echecs_global.append(t)

    def succes(self, ip: str) -> None:
        with self.verrou:
            self.echecs_ip.pop(ip, None)


# ---------------------------------------------------------------- vérifications
def decoder_hachage(valeur: str) -> str:
    """Le hachage est stocké en base64 (préfixe b64:) pour éviter les « $ » dans le fichier env."""
    import base64

    valeur = valeur.strip().strip("'\"")
    if valeur.startswith("b64:"):
        return base64.b64decode(valeur[4:]).decode()
    return valeur


def encoder_hachage(hachage: str) -> str:
    import base64

    return "b64:" + base64.b64encode(hachage.encode()).decode()


def verifier_mot_de_passe(mot_de_passe: str, hachage: str) -> bool:
    from argon2 import PasswordHasher
    from argon2.exceptions import Argon2Error, InvalidHashError

    hachage = decoder_hachage(hachage)
    try:
        return PasswordHasher().verify(hachage, mot_de_passe)
    except (Argon2Error, InvalidHashError):
        return False


def verifier_totp(code: str, secret: str) -> bool:
    import pyotp

    code = "".join(c for c in code if c.isdigit())
    return len(code) == 6 and pyotp.TOTP(secret).verify(code, valid_window=1)


def hacher(mot_de_passe: str) -> str:
    from argon2 import PasswordHasher

    return PasswordHasher().hash(mot_de_passe)


def nouveau_secret_totp() -> str:
    import pyotp

    return pyotp.random_base32()


def uri_totp(secret: str, compte: str = "PEA Tracker") -> str:
    import pyotp

    return pyotp.TOTP(secret).provisioning_uri(name=compte, issuer_name="PEA Tracker")


def emails_autorises() -> set[str]:
    return {e.strip().lower() for e in os.environ.get("AUTH_ALLOWED_EMAILS", "").split(",") if e.strip()}


def email_autorise(email: str | None) -> bool:
    autorises = emails_autorises()
    return bool(email) and bool(autorises) and email.strip().lower() in autorises


# ---------------------------------------------------------------- écriture des secrets Streamlit
def ecrire_secrets_streamlit(dossier: str) -> bool:
    """Écrit .streamlit/secrets.toml pour st.login à partir des variables d'environnement."""
    if mode() != "google":
        return False
    import json

    valeurs = {
        "redirect_uri": os.environ.get("AUTH_REDIRECT_URI", ""),
        "cookie_secret": os.environ.get("AUTH_COOKIE_SECRET", ""),
        "client_id": os.environ.get("GOOGLE_CLIENT_ID", ""),
        "client_secret": os.environ.get("GOOGLE_CLIENT_SECRET", ""),
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    }
    manquantes = [k for k, v in valeurs.items() if not v]
    if manquantes:
        raise SystemExit(f"AUTH_MODE=google : variables manquantes pour {', '.join(manquantes)}")
    if len(valeurs["cookie_secret"]) < 32:
        raise SystemExit("AUTH_COOKIE_SECRET doit faire au moins 32 caractères.")
    os.makedirs(dossier, exist_ok=True)
    chemin = os.path.join(dossier, "secrets.toml")
    # json.dumps produit des chaînes valides en TOML (guillemets et échappements)
    contenu = "[auth]\n" + "".join(f"{k} = {json.dumps(v)}\n" for k, v in valeurs.items())
    with open(chemin, "w", encoding="utf-8") as f:
        f.write(contenu)
    os.chmod(chemin, 0o600)
    return True


# ---------------------------------------------------------------- porte d'entrée Streamlit
def ip_depuis_entetes(entetes: dict) -> str:
    """Adresse du client vue par le proxy inversé du Synology.

    X-Real-IP est posé par le proxy lui-même ; dans X-Forwarded-For, seule la DERNIÈRE adresse
    est ajoutée par le proxy (les précédentes peuvent être inventées par le client).
    """
    h = {k.lower(): v for k, v in (entetes or {}).items()}
    if h.get("x-real-ip"):
        return h["x-real-ip"].strip()
    if h.get("x-forwarded-for"):
        return h["x-forwarded-for"].split(",")[-1].strip()
    return "local"


def _ip_client(st) -> str:
    return ip_depuis_entetes(dict(st.context.headers or {}))


def exiger(st) -> None:
    """À appeler en haut de l'appli : arrête le rendu tant que l'utilisateur n'est pas authentifié."""
    m = mode()
    if m == "aucune":
        return
    if m == "google":
        _google(st)
    else:
        _mot_de_passe(st)


def bouton_deconnexion(st, info=None, bouton=None) -> None:
    """Affiche l'utilisateur connecté et le bouton de déconnexion en haut à droite de la page.
    `info` et `bouton` : colonnes où les placer (sinon une ligne dédiée est créée)."""
    m = mode()
    if m == "google" and st.user.get("is_logged_in", False):
        libelle = f"Connecté : {st.user.get('email', '')}"
    elif m == "motdepasse" and st.session_state.get("_auth_ok"):
        libelle = "Connecté"
    else:
        return
    if info is None or bouton is None:
        _, info, bouton = st.columns([6, 3, 1.5], vertical_alignment="center")
    info.markdown(f"<div style='text-align:right;font-size:0.85rem;opacity:0.7'>{html.escape(libelle)}</div>",
                  unsafe_allow_html=True)
    if bouton.button("Se déconnecter", key="deconnexion_haut", width="stretch"):
        if m == "google":
            st.logout()
        else:
            st.session_state.clear()
            st.rerun()


def _ecran(st, titre: str):
    st.markdown(f"<div style='max-width:380px;margin:8vh auto 0'><h2>🔒 {titre}</h2></div>",
                unsafe_allow_html=True)
    _, centre, _ = st.columns([1, 2, 1])
    return centre


def _google(st) -> None:
    if not st.user.get("is_logged_in", False):
        with _ecran(st, "PEA Tracker"):
            st.write("Connexion requise.")
            if st.button("Se connecter avec Google", type="primary"):
                st.login()
        st.stop()
    email = st.user.get("email")
    if not (email_autorise(email) and st.user.get("email_verified", True)):
        with _ecran(st, "Accès refusé"):
            st.write(f"Le compte {email or 'inconnu'} n'est pas autorisé.")
            if st.button("Se déconnecter"):
                st.logout()
        st.stop()


def _limiteur(st) -> Limiteur:
    @st.cache_resource
    def _l() -> Limiteur:
        return Limiteur()
    return _l()


def _mot_de_passe(st) -> None:
    ss = st.session_state
    if ss.get("_auth_ok") and time.time() - ss.get("_auth_vu", 0) < INACTIVITE_S:
        ss["_auth_vu"] = time.time()
        return
    ss.pop("_auth_ok", None)

    hachage = os.environ.get("AUTH_PASSWORD_HASH", "").strip()
    secret = os.environ.get("AUTH_TOTP_SECRET", "").strip()
    if not hachage:
        with _ecran(st, "Configuration incomplète"):
            st.error("AUTH_MODE=motdepasse mais AUTH_PASSWORD_HASH est vide. Lance `python auth.py` "
                     "dans le conteneur pour le générer.")
        st.stop()

    lim, ip = _limiteur(st), _ip_client(st)
    with _ecran(st, "PEA Tracker"):
        attente = lim.bloque(ip)
        if attente:
            st.error(f"Trop de tentatives. Réessaie dans {attente // 60 + 1} min.")
            st.stop()
        with st.form("connexion"):
            mdp = st.text_input("Mot de passe", type="password")
            code = st.text_input("Code à 6 chiffres", max_chars=7) if secret else ""
            ok = st.form_submit_button("Se connecter", type="primary")
        if ok:
            valide = verifier_mot_de_passe(mdp, hachage) and (not secret or verifier_totp(code, secret))
            if valide:
                lim.succes(ip)
                ss["_auth_ok"], ss["_auth_vu"] = True, time.time()
                st.rerun()
            lim.echec(ip)
            time.sleep(1.5)
            st.error("Identifiants incorrects.")
    st.stop()


# ---------------------------------------------------------------- ligne de commande
def _cli() -> None:
    import getpass

    print("Génération des secrets pour AUTH_MODE=motdepasse\n")
    while True:
        a = getpass.getpass("Nouveau mot de passe (12 caractères minimum) : ")
        if len(a) < 12:
            print("Trop court.")
            continue
        if hmac.compare_digest(a, getpass.getpass("Confirme : ")):
            break
        print("Les deux saisies diffèrent.")
    secret = nouveau_secret_totp()
    print("\nÀ copier dans app.env :\n")
    print("AUTH_MODE=motdepasse")
    print(f"AUTH_PASSWORD_HASH={encoder_hachage(hacher(a))}")
    print(f"AUTH_TOTP_SECRET={secret}")
    print("\nDans ton appli d'authentification (Google Authenticator, Microsoft Authenticator, "
          "Bitwarden…), ajoute ce compte avec la clé ci-dessus ou ce lien :")
    print(uri_totp(secret))


if __name__ == "__main__":
    _cli()

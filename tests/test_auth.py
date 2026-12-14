import pyotp
import pytest

import auth


def test_mot_de_passe_et_base64():
    h = auth.encoder_hachage(auth.hacher("correct horse battery"))
    assert h.startswith("b64:") and "$" not in h
    assert auth.verifier_mot_de_passe("correct horse battery", h)
    assert not auth.verifier_mot_de_passe("mauvais", h)
    assert not auth.verifier_mot_de_passe("x", "pas-un-hachage")


def test_totp():
    s = auth.nouveau_secret_totp()
    assert auth.verifier_totp(pyotp.TOTP(s).now(), s)
    assert auth.verifier_totp(pyotp.TOTP(s).now()[:3] + " " + pyotp.TOTP(s).now()[3:], s)
    assert not auth.verifier_totp("000000", s) or pyotp.TOTP(s).now() == "000000"
    assert not auth.verifier_totp("12345", s)


def test_limiteur_par_ip_et_global():
    lim, t = auth.Limiteur(), 1_000_000.0
    for _ in range(auth.MAX_ECHECS_IP):
        assert lim.bloque("1.1.1.1", t) == 0
        lim.echec("1.1.1.1", t)
    assert lim.bloque("1.1.1.1", t) > 0
    assert lim.bloque("2.2.2.2", t) == 0
    assert lim.bloque("1.1.1.1", t + auth.BLOCAGE_IP_S + 1) == 0
    lim2 = auth.Limiteur()
    for i in range(auth.MAX_ECHECS_GLOBAL):
        lim2.echec(f"82.65.1.{i}", t)
    assert lim2.bloque("9.9.9.9", t) > 0
    assert lim2.bloque("192.168.1.10", t) == 0          # réseau local jamais bloqué par le compteur général


def test_emails_autorises(monkeypatch):
    monkeypatch.setenv("AUTH_ALLOWED_EMAILS", "Moi@Gmail.com, autre@x.fr")
    assert auth.email_autorise("moi@gmail.com")
    assert not auth.email_autorise("pirate@gmail.com")
    monkeypatch.setenv("AUTH_ALLOWED_EMAILS", "")
    assert not auth.email_autorise("moi@gmail.com")   # liste vide : personne


def test_secrets_google(tmp_path, monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "google")
    monkeypatch.setenv("AUTH_REDIRECT_URI", "https://pea.exemple.fr/oauth2callback")
    monkeypatch.setenv("AUTH_COOKIE_SECRET", "x" * 40)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", 'id"avec"guillemets')
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secret")
    assert auth.ecrire_secrets_streamlit(str(tmp_path))
    import tomllib
    d = tomllib.loads((tmp_path / "secrets.toml").read_text())["auth"]
    assert d["client_id"] == 'id"avec"guillemets' and d["redirect_uri"].endswith("/oauth2callback")
    monkeypatch.setenv("AUTH_COOKIE_SECRET", "court")
    with pytest.raises(SystemExit):
        auth.ecrire_secrets_streamlit(str(tmp_path))


def test_ip_non_falsifiable():
    assert auth.ip_depuis_entetes({"X-Forwarded-For": "1.2.3.4, 82.65.1.1"}) == "82.65.1.1"
    assert auth.ip_depuis_entetes({"X-Real-IP": "82.65.1.1", "X-Forwarded-For": "1.2.3.4"}) == "82.65.1.1"
    assert auth.ip_depuis_entetes({}) == "local"


def test_reseau_local_hors_compteur_global():
    lim, t = auth.Limiteur(), 1_000_000.0
    for _ in range(50):
        lim.echec("192.168.1.66", t)
    assert lim.bloque("192.168.1.66", t) > 0             # bloqué individuellement…
    assert lim.bloque("82.65.1.1", t) == 0               # …sans bloquer les autres
    assert auth.est_local("local") and auth.est_local("10.1.2.3") and not auth.est_local("82.65.1.1")

# PEA Tracker

Suivi d'un PEA Fortuneo (ou d'un autre courtier) : positions, frais, plus-values réalisées et
latentes, historique des gains, signaux **Vendre / Alléger / Conserver / Renforcer** sur les lignes
détenues et rapport quotidien par mail. Tourne dans Docker, pensé pour un NAS Synology.

> Les signaux viennent de règles techniques simples. Ce n'est pas un conseil en investissement.

## Sommaire

- [Installer sur un Synology](#installer-sur-un-synology)
- [Exposer sur Internet](#exposer-sur-internet)
- [Mettre à jour](#mettre-à-jour)
- [Saisir ses opérations](#saisir-ses-opérations)
- [Comment sont calculés les frais et les gains](#comment-sont-calculés-les-frais-et-les-gains)
- [Les signaux](#les-signaux)
- [Rapport quotidien par mail](#rapport-quotidien-par-mail)
- [Publier une nouvelle version](#publier-une-nouvelle-version)

## Installer sur un Synology

Prérequis : DSM 7.2 ou plus, paquet **Container Manager** (Centre de paquets).

1. **File Station** → dossier partagé `docker` → crée le dossier `pea-tracker`, et dedans un
   dossier `data`.
2. Dépose dans `docker/pea-tracker` le fichier `docker-compose.yml` et les trois modèles de
   secrets, renommés sans `.example` :

   | Fichier | Conteneur | Contient |
   |---|---|---|
   | `app.env` | pea-tracker (exposé) | connexion à l'appli, jeton Watchtower |
   | `rapport.env` | pea-rapport | messagerie, webhook Home Assistant |
   | `watchtower.env` | Watchtower | jeton Watchtower (le même que dans `app.env`) |

   Choisis pour `WATCHTOWER_HTTP_API_TOKEN` une longue chaîne aléatoire. Dans File Station,
   clic droit sur chaque fichier `.env` → **Propriétés → Autorisation** : retire l'accès à tout
   autre utilisateur que toi.
3. **Container Manager** → **Projet** → **Créer** :
   - Nom : `pea-tracker`
   - Chemin : `/docker/pea-tracker`
   - Source : *Utiliser le docker-compose.yml existant*
   - Passe l'écran « Portail web » → **Terminé**.

   Container Manager télécharge l'image depuis `ghcr.io/jgondellier/pea-tracker` et démarre trois
   conteneurs : `pea-tracker` (l'appli), `pea-rapport` (le mail) et `pea-watchtower` (les mises à jour).
4. Par défaut, l'appli n'écoute que sur le NAS lui-même (`127.0.0.1:8501`) : on y accède par
   le proxy inversé en HTTPS (voir [Exposer sur Internet](#exposer-sur-internet)), y compris
   depuis la maison. Pour un simple accès local sans proxy, remplace dans `docker-compose.yml`
   `"127.0.0.1:8501:8501"` par `"8501:8501"` et ouvre `http://IP-DU-NAS:8501`.

**Tes données** (`operations.csv`, `config.yaml`) sont dans `/docker/pea-tracker/data` et
ne quittent jamais le NAS. Inclus ce dossier dans Hyper Backup.

**Accès depuis l'extérieur** : voir [Exposer sur Internet](#exposer-sur-internet). Sans
connexion configurée, l'appli affiche un avertissement et ne doit servir qu'en réseau local.

**Venant de la version 1** : copie ton ancien `data/portefeuille.csv` dans le nouveau dossier
`data`. Au premier lancement, chaque ligne devient un achat de reprise (quantité × PRU) et le
fichier est renommé `portefeuille.csv.migre`.

## Exposer sur Internet

Quatre couches, à mettre en place **dans cet ordre** :

| Couche | Protège contre |
|---|---|
| 1. Connexion dans l'appli (Google ou mot de passe + code) | accès par quelqu'un d'autre |
| 2. HTTPS via le proxy inversé du Synology | interception du mot de passe et des données |
| 3. Pare-feu DSM limité à la France | la plupart des robots qui scannent Internet |
| 4. Seul le port 443 ouvert sur la box | exposition du reste du NAS |

### 1. Activer la connexion

**Option A, compte Google (recommandée)** : pas de mot de passe à gérer, la double
authentification de ton compte Google s'applique, session de 30 jours.

1. [console.cloud.google.com](https://console.cloud.google.com) → crée un projet `pea-tracker`.
2. **API et services → Écran de consentement OAuth** (ou *Google Auth Platform*) : type
   *Externe*, nom `PEA Tracker`, ton adresse comme e-mail d'assistance. Dans *Audience*,
   ajoute ton adresse comme utilisateur test.
3. **Identifiants → Créer des identifiants → ID client OAuth** : type *Application Web*,
   URI de redirection autorisé : `https://pea.TONNOM.synology.me/oauth2callback`
   (le domaine de l'étape 2 ci-dessous).
4. Dans `app.env` :
   ```
   AUTH_MODE=google
   AUTH_REDIRECT_URI=https://pea.TONNOM.synology.me/oauth2callback
   AUTH_COOKIE_SECRET=<au moins 32 caractères aléatoires>
   GOOGLE_CLIENT_ID=<ID client>
   GOOGLE_CLIENT_SECRET=<code secret du client>
   AUTH_ALLOWED_EMAILS=ton.adresse@gmail.com
   ```
   Seules les adresses de `AUTH_ALLOWED_EMAILS` peuvent entrer ; une liste vide ne laisse
   entrer personne.

**Option B, mot de passe + code à 6 chiffres** : onglet **Réglages → Sécurité** (accessible
tant qu'aucune connexion n'est configurée, donc en réseau local). Choisis un mot de passe de
12 caractères ou plus, scanne le QR code avec ton appli d'authentification (Google
Authenticator, Microsoft Authenticator, Bitwarden…) et copie les trois lignes affichées dans
`app.env`. En ligne de commande : `docker exec -it pea-tracker python auth.py`.
Protections : hachage Argon2, blocage d'une adresse 15 min après 5 échecs, blocage général
après 20 échecs en une heure, déconnexion après 1 h d'inactivité. La connexion est à refaire
à chaque rechargement de la page.

Puis Container Manager → Projet → **Arrêter** → **Démarrer**, et vérifie en réseau local que
l'écran de connexion apparaît.

### 2. HTTPS avec le proxy inversé du Synology

1. **Nom de domaine** : Panneau de configuration → **Accès externe → DDNS → Ajouter** →
   fournisseur *Synology* → nom `TONNOM.synology.me` → coche l'obtention d'un certificat
   Let's Encrypt. Le certificat couvre aussi `*.TONNOM.synology.me`, donc `pea.TONNOM.synology.me`.
2. **Proxy inversé** : Panneau de configuration → **Portail de connexion → Avancé →
   Proxy inversé → Créer** :
   - Source : protocole **HTTPS**, nom d'hôte `pea.TONNOM.synology.me`, port **443**,
     coche **Activer HSTS** ;
   - Destination : protocole **HTTP**, nom d'hôte `localhost`, port **8501** ;
   - onglet **En-tête personnalisé → Créer → WebSocket** (indispensable : sans lui la page
     reste blanche).
3. **Certificat** : Panneau de configuration → **Sécurité → Certificat → Paramètres** →
   associe le certificat `TONNOM.synology.me` à `pea.TONNOM.synology.me`.
4. Facultatif mais conseillé : dans `docker-compose.yml`, remplace `"8501:8501"` par
   `"127.0.0.1:8501:8501"` pour que l'appli ne soit plus joignable qu'en HTTPS.

### 3. Pare-feu DSM

Panneau de configuration → **Sécurité → Pare-feu** → active-le → **Modifier les règles**,
dans cet ordre :

1. Autoriser tous les ports depuis ton réseau local (ex. `192.168.1.0/24`).
2. Autoriser le port **443** depuis l'emplacement **France** (ajoute les pays où tu voyages).
3. Refuser tout le reste.

Active aussi **Sécurité → Protection → Blocage automatique** pour les connexions à DSM.

### 4. Box / routeur

Redirige **uniquement** le port externe **443** vers le port 443 du NAS (routeur Asus :
*WAN → Serveur virtuel / Redirection de port*). N'ouvre jamais 5000, 5001 ni 8501.

### Vérifier

Depuis le téléphone en 4G (hors Wi-Fi) : `https://pea.TONNOM.synology.me` doit afficher le
cadenas du navigateur puis l'écran de connexion, et `http://TON-IP-PUBLIQUE:8501` ne doit
pas répondre.

## Mettre à jour

L'appli vérifie GitHub toutes les 6 heures et affiche un bandeau quand une version sort.
**Rien n'est installé sans ton clic** sur **Mettre à jour** : tu lis d'abord les nouveautés.
Pour une installation automatique chaque nuit, ajoute à la commande de Watchtower
`--http-api-periodic-polls --schedule "0 0 4 * * *"` (au prix d'une confiance totale dans la
chaîne GitHub, voir [Sécurité](#sécurité)).
- **Sans Watchtower** (si tu supprimes ce service du `docker-compose.yml`) : Container Manager →
  **Projet** → `pea-tracker` → **Arrêter** → onglet **Image** → `ghcr.io/jgondellier/pea-tracker`
  → **Mettre à jour** → relance le projet.

Watchtower ne touche qu'aux conteneurs portant l'étiquette
`com.centurylinklabs.watchtower.enable=true`, donc uniquement ceux de ce projet. Il a besoin
d'accéder au socket Docker du NAS : c'est la condition de la mise à jour automatique.

## Saisir ses opérations

### Importer l'historique Fortuneo

Dans ton espace Fortuneo, exporte l'historique des opérations du PEA (Excel ou CSV), puis
onglet **Opérations → Importer un historique** :

1. Dépose le fichier. Les colonnes (libellé, opération, date, quantité, prix, montant brut,
   courtage, montant net) sont reconnues ; tu peux les corriger dans « Colonnes reconnues ».
2. Les valeurs connues reçoivent leur ticker d'office ; pour les autres, clique sur
   **Rechercher les tickers automatiquement** ou saisis-les. Les correspondances sont mémorisées.
3. Vérifie l'aperçu (OK / déjà présentes / à compléter / ignorées) et clique sur **Importer**.

Ce que fait l'import :

| Ligne de l'export | Traitement |
|---|---|
| Achat comptant / Vente comptant | achat / vente, courtage repris de l'export |
| TAXE TRANSAC FINAN | ajoutée à la TTF de l'achat du même jour sur la même valeur |
| Encaissement coupons intérêt/dividende | dividende |
| OST de création de coupons | ignorée (annonce du coupon, encaissé quelques jours après) |
| Versement, retrait, droits de garde | versement, retrait, frais |

Pour mettre à jour, réimporte un export plus récent : les opérations déjà présentes sont
reconnues (même date, même valeur, même quantité, même cours) et ignorées.

### Saisir à la main

Onglet **Opérations** :

| Type | Champs | Exemple |
|---|---|---|
| ACHAT | ticker, quantité, cours, courtage, TTF | 20 TTE.PA à 58,40 €, courtage 4,90 €, TTF 4,67 € |
| VENTE | ticker, quantité, cours, courtage | |
| DIVIDENDE | ticker, montant net crédité | |
| FRAIS | montant (droits de garde, frais divers) | |
| VERSEMENT / RETRAIT | montant | facultatif : permet de suivre le capital versé et les espèces |

Les montants exacts sont sur ton **avis d'opéré** Fortuneo. Sans lui, le courtage et la TTF sont
pré-remplis par estimation ; corrige-les si besoin.

**Ticker** : code Yahoo Finance, mnémonique + `.PA` (Paris), `.AS` (Amsterdam), `.BR`
(Bruxelles), `.DE` (Francfort)… La recherche par ISIN dans l'onglet te le donne.

**Import / export CSV** : colonnes `date,type,ticker,nom,quantite,prix,courtage,ttf,montant,note`,
dates `JJ/MM/AAAA` ou `AAAA-MM-JJ`, décimales avec point ou virgule. Exemple :
[`examples/operations-exemple.csv`](examples/operations-exemple.csv).

## Comment sont calculés les frais et les gains

**PRU** : coût moyen pondéré, frais d'achat inclus (méthode des courtiers français). Chaque achat
ajoute `quantité × cours + courtage + TTF` ; une vente retire une part du coût proportionnelle
à la quantité vendue.

**Plus-value réalisée nette** d'une vente : `quantité × cours de vente − courtage de vente −
quantité × PRU`. Chaque vente est détaillée (plus-value brute, frais d'achat imputés, frais de
vente, durée de détention).

**Plus-value latente nette** : `valeur actuelle − frais de vente estimés − coût d'achat (frais inclus)`.
C'est ce que tu gagnerais en vendant tout maintenant.

**Gain total net** : plus-values réalisées nettes + dividendes − autres frais + latent net.

**Seuil de rentabilité** : cours de vente à partir duquel la ligne ne perd rien, frais d'achat et
de vente compris.

**Estimation du courtage** (grille Fortuneo, Euronext, décembre 2026, réglable dans *Réglages*) :

| Formule | Courtage |
|---|---|
| Starter | 0 € pour le 1er ordre du mois ≤ 500 €, sinon 0,35 % |
| Progress | 4,90 € jusqu'à 3 000 €, puis 0,15 % |
| Trader Pro | 9,50 € jusqu'à 10 000 €, puis 0,10 % |
| Personnalisée | part fixe + pourcentage |

Toujours plafonné à 0,5 % du montant de l'ordre (plafond légal du PEA pour un ordre passé en ligne).

**TTF** : 0,4 % des achats (0,3 % avant le 1er avril 2025), uniquement sur les actions de
sociétés françaises de plus d'1 Md€ de capitalisation, jamais sur les ventes ni sur les ETF.
Coche les valeurs concernées dans *Réglages*.

Les prélèvements sociaux dus au retrait du PEA ne sont pas calculés.

## Les signaux

| Règle | Défaut | Effet |
|---|---|---|
| Stop-loss | −15 % sous le PRU | **VENDRE** |
| Stop suiveur | actif après +15 %, déclenché à −10 % du plus haut depuis l'achat | **VENDRE** |
| Objectif de gain | +30 % net de frais de vente | pousse vers ALLÉGER |
| RSI 14 | > 70 / < 30 | sur-achat / survente |
| Bollinger 20 j | hors bandes | idem |
| Moyenne 200 j | cours au-dessus / en dessous | filtre de tendance |
| Croisement SMA50/SMA200 | 5 dernières séances | doré (+) / de la mort (−) |
| Cours moyen 3, 6 et 12 mois | écart d'au moins 5 % | sous la moyenne : pousse vers RENFORCER (+1 par période, seulement si la tendance 200 j est intacte) · au-dessus : pousse vers ALLÉGER (−1 par période) |
| Renfort | −8 % sous le PRU et tendance intacte | pousse vers RENFORCER, avec simulation du nouveau PRU frais inclus |

Chaque signal affiche les règles qui l'ont déclenché et, pour une vente, le gain ou la perte nette
de frais. Les règles ignorent les fondamentaux, l'actualité et la fiscalité. Cours Yahoo Finance,
en différé.

## Analyse

**Face à un ETF Monde** : la question « mes choix d'actions battent-ils l'ETF que je pourrais
acheter à la place ? ». Chaque euro sorti pour un achat (frais compris) est placé le même jour
dans l'ETF de référence (courtage estimé déduit), chaque euro récupéré par une vente en est
retiré le même jour. Les deux côtés reçoivent et rendent le même argent aux mêmes dates. Le
**TRI** (taux de rendement interne) est le rendement annualisé qui tient compte de ces dates ;
sur moins d'un an il amplifie les écarts.

**Tester les signaux sur le passé** : pour chaque ligne, deux stratégies partent du même achat :

| Conserver | Suivre les signaux |
|---|---|
| acheter puis ne plus rien faire | VENDRE → tout vendre · ALLÉGER → vendre la moitié (une fois par position) · RENFORCER → racheter le montant initial (3 fois au plus, 20 séances d'écart) · après une vente totale, rachat quand cours > moyenne 50 j > moyenne 200 j |

Chaque jour, seules les données connues ce jour-là sont utilisées (vérifié par un test
automatique). Frais selon ta formule et TTF déduits à chaque ordre. Mode « Depuis mes achats »
(tes vraies dates et montants) ou « Sur plusieurs années » (1 000 € par ligne, 1 à 5 ans).
Le bouton « Essayer 16 combinaisons » rejoue tout avec d'autres seuils de stop : utile pour voir
si les stops aident, mais le meilleur réglage passé n'est pas une garantie (sur-ajustement).

**Avant de passer un ordre** : choisis la valeur, le montant et la date ; l'appli affiche le
coût (courtage, TTF), la hausse de cours nécessaire pour couvrir l'achat et la revente, et des
conseils (ordre gratuit du mois en Starter, montant à ramener sous 500 €, ordre à décaler au
mois suivant). **Ta formule est-elle la bonne ?** recalcule tous tes ordres passés avec chaque
formule Fortuneo.

## PEA & répartition

- **Ton plan** : date d'ouverture (à saisir dans Réglages, sinon date de la 1re opération), cap
  des 5 ans, versements face au plafond de 150 000 €. Sans opération VERSEMENT, les versements
  sont estimés à partir des achats, ventes et dividendes.
- **Et si je retirais ?** : avant 5 ans, un retrait clôture le plan et le gain est imposé à
  31,4 % (12,8 % d'impôt + 18,6 % de prélèvements sociaux) ; après 5 ans, seuls les
  prélèvements sociaux (18,6 % depuis le 1er janvier 2026) restent dus et le plan reste ouvert.
  La part de gain d'un retrait est proportionnelle à son montant. Hors cas particuliers.
- **Répartition** : par type (action / ETF), secteur et zone, d'après Yahoo Finance (corrigeable).

## Notifications Home Assistant

Par **webhook** : Home Assistant reçoit les alertes sur une adresse secrète qui ne peut
déclencher qu'une automatisation d'envoi de notification. Aucun jeton Home Assistant (qui
donnerait tous les droits sur la maison) n'est stocké sur le NAS.

1. Home Assistant → Paramètres → Automatisations → Créer → *Modifier en YAML* : colle
   [`docs/home-assistant-webhook.yaml`](docs/home-assistant-webhook.yaml) en remplaçant
   `webhook_id` par une longue chaîne aléatoire. L'automatisation n'accepte que les appels du
   réseau local, et seulement les niveaux *important* et *info* (jamais *critique*).
2. Dans `rapport.env` : `HA_WEBHOOK_URL=http://IP-DE-HOME-ASSISTANT:8123/api/webhook/<la chaîne>`.
3. Redémarre le projet, puis *Réglages → Tester les notifications*.

L'ancienne méthode (`HA_URL` + `HA_TOKEN`) fonctionne encore mais est signalée comme déconseillée.

Pendant la séance (jours de bourse, 9 h 15 – 17 h 45), les signaux sont recalculés toutes les
30 minutes (`ALERTES_INTERVALLE_MIN`) ; une notification part quand une ligne passe à VENDRE
(niveau *important*), ALLÉGER ou RENFORCER (niveau *info*). Chaque valeur a son tag : la
nouvelle alerte remplace l'ancienne. Bouton de test dans *Réglages*.

## Import automatique

Dépose l'export Fortuneo dans `/docker/pea-tracker/data/import` (File Station ou Synology
Drive). Le conteneur `pea-rapport` le lit dans les 5 minutes : nouvelles opérations ajoutées,
doublons ignorés, fichier rangé dans `import/traites` (ou `import/erreurs` s'il est illisible),
compte rendu dans *Opérations → Import automatique* et sur le téléphone. Les valeurs dont le
ticker est inconnu sont laissées de côté : importe alors le fichier depuis l'appli pour les
associer (la correspondance est ensuite mémorisée).

## Rapport quotidien par mail

Le conteneur `pea-rapport` envoie un mail chaque jour de bourse Euronext (hors 1er janvier,
Vendredi saint, lundi de Pâques, 1er mai, 25 et 26 décembre) à `RAPPORT_HEURE` (18:00 par défaut).

| Variable | Gmail | Outlook / Hotmail | Orange |
|---|---|---|---|
| SMTP_HOST | smtp.gmail.com | smtp-mail.outlook.com | smtp.orange.fr |
| SMTP_PORT | 587 | 587 | 465 |
| SMTP_USER | ton adresse | ton adresse | ton adresse |
| SMTP_PASSWORD | mot de passe d'application* | mot de passe | mot de passe |

\* Gmail : active la validation en 2 étapes, puis compte Google → Sécurité → Mots de passe des
applications.

`MAIL_TO` accepte plusieurs adresses séparées par des virgules. Après modification de
`rapport.env` : Container Manager → Projet → **Arrêter** puis **Démarrer**. Bouton de test dans
*Réglages*.

## Sécurité

| Couche | Protection |
|---|---|
| Accès | connexion obligatoire (Google ou mot de passe Argon2 + code TOTP), blocage après 5 échecs par adresse et 20 échecs extérieurs par heure (le réseau local n'est jamais bloqué par ce compteur général) |
| Transport | HTTPS via le proxy inversé du Synology, appli liée à `127.0.0.1` |
| Secrets | un fichier par conteneur ; l'appli exposée n'a ni mot de passe de messagerie ni accès à Home Assistant (elle demande les envois à `pea-rapport`) |
| Home Assistant | webhook local qui ne peut que notifier, au lieu d'un jeton tout-puissant |
| Mise à jour | sur demande ; actions GitHub figées par empreinte, bibliothèques Python verrouillées avec empreintes (`requirements.lock`), mises à jour proposées par Dependabot |
| Conteneurs | `no-new-privileges` ; Watchtower seul à accéder à Docker, son interface n'est pas exposée |
| Données | opérations et réglages restent sur le NAS, jamais dans le dépôt |

À faire de ton côté : **double authentification sur ton compte GitHub** (Settings → Password
and authentication), droits limités sur les fichiers `.env`, et vérifier ce qu'affiche le port
443 du NAS quand on l'appelle par son adresse IP (rien d'autre que l'appli ne doit être exposé).

### Migrer depuis la 2.5.0

1. Remplace `docker-compose.yml` par celui de ce dépôt.
2. Crée `app.env`, `rapport.env` et `watchtower.env` à partir des modèles en répartissant ton
   ancien `rapport.env` : connexion (`AUTH_*`, `GOOGLE_*`) → `app.env` ; messagerie →
   `rapport.env` ; `WATCHTOWER_HTTP_API_TOKEN` → `app.env` **et** `watchtower.env`.
3. Remplace `HA_URL`/`HA_TOKEN` par `HA_WEBHOOK_URL` (voir Notifications), puis **révoque
   l'ancien jeton** dans ton profil Home Assistant.
4. Container Manager → Projet → `pea-tracker` → **Arrêter**, puis **Construire** (ou Action →
   Nettoyer puis Démarrer) pour prendre en compte le nouveau fichier.

## Développer

```bash
pip install --require-hashes -r requirements.lock && pip install pytest
python -m pytest                      # tests (sans réseau)
cd app && PEA_DATA_DIR=../data streamlit run app.py
# ou avec Docker, à partir du code local :
docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build
```

| Fichier | Rôle |
|---|---|
| `app/journal.py` | opérations → positions, PRU, ventes, flux |
| `app/frais.py` | courtage, TTF, seuil de rentabilité, simulation |
| `app/analyse.py` | positions valorisées, résumé, par ligne, par année, série quotidienne |
| `app/signals.py` | indicateurs et règles de signal |
| `app/rapport.py` | mail quotidien et planificateur |
| `app/comparaison.py` | comparaison avec un ETF de référence, TRI |
| `app/backtest.py` | test des signaux sur l'historique |
| `app/importation.py` | import des exports de courtier |
| `app/notifications.py` | notifications Home Assistant |
| `app/fiscalite.py` | 5 ans, plafond, estimation d'un retrait |
| `app/repartition.py` | répartition et concentration |
| `app/maj.py` | détection des versions GitHub, appel à Watchtower |
| `app/app.py` | interface Streamlit |

## Publier une nouvelle version

1. Modifie le code, ajoute une section `## X.Y.Z` en haut de `CHANGELOG.md`.
2. Si `requirements.txt` a changé : `uv pip compile requirements.txt --universal --python-version 3.12
   --generate-hashes -o requirements.lock`.
3. Mets le même numéro dans `VERSION` et pousse sur `main`.

Le workflow *Publier une version* lance les tests, construit l'image (amd64 et arm64), la publie
sur `ghcr.io/jgondellier/pea-tracker` (`X.Y.Z` et `latest`) et crée la release GitHub avec les
notes du changelog. Les applis installées la détectent dans les 6 heures.

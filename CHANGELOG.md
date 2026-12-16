# Nouveautés

## 2.6.4 — correctif : plantage « StreamlitValueAboveMaxError »

- **PEA & répartition** : le montant proposé dans « Et si je retirais ? » était arrondi à l'euro
  supérieur et pouvait dépasser la valeur du PEA (ex. 3 249,99 € → 3 250 €), ce qui faisait
  planter la page. Il est désormais borné à la valeur du PEA.
- **Réglages, simulation d'ordre, backtest** : les valeurs par défaut des curseurs et champs sont
  ramenées dans leurs bornes, pour éviter le même plantage avec une configuration hors limites.

## 2.6.3 — détail : graphique « Cours et moyennes » à part

- **Détail d'une ligne** : le cours et les moyennes (50 j, 200 j, 1 semaine, 1 mois, 3, 6 et
  12 mois) ont leur propre graphique. Le second graphique garde les bandes de Bollinger, le PRU,
  le stop-loss, l'objectif et les achats/ventes, sans le cours ni les moyennes. Le reste de la
  page est inchangé.

## 2.6.2 — détail : moyennes 6 et 12 mois, en-tête compact

- **Détail d'une ligne** : cours moyens 6 et 12 mois affichés à côté des moyennes 1 semaine,
  1 mois et 3 mois (mêmes valeurs que la règle des signaux), et tracés sur le graphique.
- **En-tête plus compact** : moins de marge en haut de page, titre et bouton de déconnexion sur
  la même ligne.

## 2.6.1 — interface

- **Connexion en haut à droite** : le compte connecté et le bouton « Se déconnecter » sont
  désormais en haut à droite de la page, et non plus dans la barre latérale.

## 2.6.0 — signaux : cours moyen 3, 6 et 12 mois

- **Signaux : cours moyen 3, 6 et 12 mois.** Pour chaque période, un cours au moins 5 % sous sa
  moyenne pousse vers RENFORCER (si la tendance 200 jours est intacte), un cours au moins 5 %
  au-dessus pousse vers ALLÉGER. Seuil réglable dans Réglages → Signaux ; pris en compte aussi
  par le test des signaux sur N ans.

## 2.5.1 — sécurité

⚠️ Change la configuration : suis « Migrer depuis la 2.5.0 » dans le README.

- **Home Assistant par webhook** : plus aucun jeton Home Assistant sur le NAS ; le webhook ne
  peut que déclencher la notification (modèle d'automatisation fourni, local uniquement).
- **Un fichier de secrets par conteneur** (`app.env`, `rapport.env`, `watchtower.env`). L'appli
  exposée n'a plus ni mot de passe de messagerie ni accès à Home Assistant : ses boutons de test
  passent une demande au conteneur `pea-rapport`, qui affiche aussi son état dans Réglages.
- **Mise à jour sur demande** : Watchtower n'installe plus rien seul la nuit, seulement au clic.
- **Chaîne de construction figée** : actions GitHub par empreinte, bibliothèques Python
  verrouillées avec empreintes vérifiées à l'installation, Dependabot pour les mises à jour.
- Appli liée à `127.0.0.1` (accès par le proxy HTTPS), `no-new-privileges` sur les conteneurs,
  lecture des fichiers Excel protégée (defusedxml).
- Le réseau local n'est plus compté dans le blocage général après 20 échecs : un attaquant ne
  peut plus t'empêcher de te connecter depuis chez toi.

## 2.5.0

- **Notifications Home Assistant** : pendant la séance (9 h 15 – 17 h 45, toutes les 30 min),
  une alerte sur le téléphone quand une ligne passe à VENDRE, ALLÉGER ou RENFORCER, via
  `script.notifier` (niveau, cible, tag qui remplace l'alerte précédente) ou un service `notify`.
  Bouton de test dans Réglages.
- **Import automatique** : un export déposé dans `data/import` sur le NAS est importé dans les
  5 minutes, sans doublons, puis rangé dans `import/traites` (ou `import/erreurs`), avec compte
  rendu dans l'appli et sur le téléphone.
- **Onglet PEA & répartition** :
  - date d'ouverture, cap des 5 ans, versements face au plafond de 150 000 € ;
  - « Et si je retirais ? » : part de gain, prélèvements sociaux (18,6 % depuis 2026), impôt
    (12,8 % avant 5 ans), net perçu, avertissement de clôture avant 5 ans ;
  - répartition par type, secteur et zone (Yahoo Finance, corrigeable), constats de concentration.

## 2.4.0

Onglet **Analyse** :

- **Avant de passer un ordre** : courtage, TTF, total en € et en %, hausse nécessaire pour être
  rentable après revente, nombre de titres au dernier cours, et conseils : ordre gratuit Starter
  (1er ordre du mois ≤ 500 €), montant à ne pas dépasser, mois suivant, poids de la TTF.
- **Ta formule de courtage est-elle la bonne ?** : tes ordres passés recalculés avec Starter,
  Progress et Trader Pro, comparés à ce que tu as réellement payé.

## 2.3.0

Nouvel onglet **Analyse** :

- **Face à un ETF Monde** : chaque euro investi (frais compris) est rejoué le même jour dans un ETF
  de référence (Amundi PEA Monde par défaut, au choix iShares World PEA, MSCI World, S&P 500,
  CAC 40), chaque euro récupéré par une vente en est retiré le même jour. Gain comparé, rendement
  annualisé (TRI) tenant compte des dates, courbe du gain cumulé et écart ligne par ligne.
- **Tester les signaux sur le passé** : les règles sont rejouées jour par jour, avec les seules
  données connues ce jour-là, depuis tes achats ou sur 1 à 5 ans. Comparaison avec la simple
  conservation, frais compris, détail des ordres simulés.
- **Essai de 16 réglages** de stop-loss et de stop suiveur, tes réglages actuels mis en évidence.

## 2.2.1

- Correction : l'import d'un export Fortuneo plantait (« UnicodeDecodeError ») avec l'ancien
  bouton « Importer un CSV », qui ne lisait que l'UTF-8 alors que Fortuneo exporte en
  Windows-1252. Ce bouton est supprimé : un seul import, « Importer un historique », lit
  l'export Fortuneo comme le CSV exporté par l'appli, quel que soit l'encodage.

## 2.2.0

- **Import de l'historique Fortuneo** (Excel ou CSV), onglet *Opérations* :
  - colonnes reconnues automatiquement, modifiables avant validation ;
  - achats, ventes, dividendes (« Encaissement coupons »), versements, frais ;
  - lignes « TAXE TRANSAC FINAN » rattachées à l'achat du même jour (réparties selon les
    quantités s'il y a plusieurs achats), lignes « OST de création de coupons » ignorées pour
    ne pas compter deux fois les dividendes ;
  - tickers des valeurs courantes (CAC 40, ETF PEA Amundi, iShares, BNP) trouvés d'office,
    recherche Yahoo pour les autres, correspondances mémorisées ;
  - réimport sans doublons : seules les nouvelles opérations sont ajoutées ;
  - valeurs soumises à la TTF cochées automatiquement dans les réglages.
- **Bouton « Mettre à jour »** en haut de l'appli dès qu'une version sort, avec les nouveautés.

## 2.1.0

- **Connexion obligatoire** pour exposer l'appli sur Internet, au choix :
  - compte Google (OpenID Connect), limité aux adresses autorisées, session de 30 jours ;
  - mot de passe haché en Argon2 + code à 6 chiffres (TOTP), blocage d'une adresse après
    5 échecs pendant 15 minutes et blocage général après 20 échecs en une heure,
    déconnexion après 1 heure d'inactivité.
- Générateur de mot de passe et de QR code dans *Réglages → Sécurité*.
- Rien ne s'affiche avant la connexion ; bouton de déconnexion.
- Configuration Streamlit durcie (protection XSRF, détails d'erreur masqués, import limité à 5 Mo).
- README : procédure complète pour exposer l'appli en HTTPS via le Synology.

## 2.0.0

- **Journal des opérations** : achats, ventes, dividendes, frais, versements et retraits, saisis
  depuis l'appli (frais pré-remplis) ou importés en CSV. L'ancien `portefeuille.csv` est repris
  automatiquement.
- **Frais** : PRU au coût moyen pondéré frais inclus, courtage Fortuneo (Starter, Progress,
  Trader Pro) plafonné à 0,5 %, TTF 0,4 %, frais de vente estimés, seuil de rentabilité,
  simulateur d'ordre.
- **Historique & gains** : valeur vs coût dans le temps, gain cumulé, gains par année, par ligne
  (y compris lignes soldées), détail de chaque vente, total des frais.
- Signaux : objectif de gain calculé net de frais, effet d'un renfort sur le PRU.
- Rapport mail : gain total net et frais payés.
- Mise à jour : image Docker publiée sur ghcr.io, bandeau « nouvelle version » et bouton
  d'installation via Watchtower.

## 1.0.0

- Tableau de bord, signaux, moyennes 1 semaine / 1 mois / 3 mois, rapport mail quotidien.

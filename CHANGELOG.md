# Nouveautés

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

# Explorateur S3

Client de bureau moderne, ultra-rapide et léger pour stockages compatibles S3 (AWS S3, Ceph RGW, MinIO, Dell EMC ECS, Google Cloud Storage…), développé en **Go** avec **Wails v2** et un frontend soigné inspiré du Finder macOS (HTML5 / TypeScript / CSS Vanilla).

---

## Fonctionnalités principales

- **Compatibilité S3 universelle** :
  - Mode Path-Style forcé par défaut.
  - Suppression automatique des checksums superflus (évite les erreurs 400/501 sur MinIO, Ceph et GCS).
  - Injection automatique du header `Content-MD5` sur `DeleteObjects` (Dell EMC ECS) avec repli unitaire `DeleteObject`.
  - Désactivation configurable de la validation TLS (`verify_ssl = false`) par profil pour certificats internes auto-signés.
- **Interface native macOS & Finder** :
  - Modes **Clair** et **Sombre** dynamiques avec détection automatique du système et bascule manuelle Soleil/Lune.
  - Barre latérale redimensionnable : gestion des comptes (ajout/édition/suppression, test de connexion) et liste des buckets triés naturellement.
  - Barre d'outils complète : historique de navigation (Précédent / Suivant / Dossier parent), fil d'Ariane cliquable avec copie directe de l'URI `s3://`, recherche instantanée avec filtre en temps réel.
  - Colonnes triables (Nom avec tri naturel, Date de modification, Taille, Type), sélection multiple, navigation clavier fluide (`Flèches`, `Entrée`, `Retour arrière`, `Cmd+A`, `Cmd+C`, `Cmd+Backspace`).
  - **Coup d'œil (Quick Look avec barre d'Espace)** et volet Inspecteur : aperçu des images et des fichiers texte/code (jusqu'à 128 Ko), métadonnées complètes, calcul récursif de la taille des dossiers, génération et copie de lien présigné (valable 7 jours), ouverture locale temporaire.
  - **Transferts concurrents & file de tâches** : téléversements et téléchargements en arrière-plan avec goroutines Go, barre de progression en temps réel, vitesse de transfert, estimation du temps restant (ETA), et possibilité d'annulation instantanée.
- **Stockage rétrocompatible & Mode portable** :
  - 100 % rétrocompatible avec le format `profiles.json` existant (import/export `.s3cfg`).
  - Détection automatique du mode portable (`explorateur-s3-portable-data` à côté du `.app` sur macOS, ou dossier `data` à côté de l'exécutable sur Windows/Linux).

---

## Prérequis

- **Go 1.21+** ([Télécharger Go](https://go.dev/dl/))
- **Node.js 18+** & npm ([Télécharger Node.js](https://nodejs.org/))
- **Wails v2 CLI** :
  ```bash
  go install github.com/wailsapp/wails/v2/cmd/wails@latest
  ```

---

## Développement local

Pour lancer l'application en mode développement avec rechargement à chaud (Hot Reload) :

```bash
# Lancement du serveur de dev Wails
wails dev
```

---

## Compilation & Packaging

### En une seule commande

Sur macOS / Linux :
```bash
./build.sh
```

Sur Windows :
```cmd
build.bat
```

### Avec la CLI Wails directement

```bash
# macOS (Apple Silicon arm64)
wails build -platform darwin/arm64

# macOS (Universel Apple Silicon + Intel)
wails build -platform darwin/universal

# Windows (x64)
wails build -platform windows/amd64

# Linux (x64)
wails build -platform linux/amd64
```

L'exécutable compilé est généré dans `build/bin/` :
- **macOS** : `build/bin/Explorateur S3.app`
- **Windows** : `build/bin/Explorateur S3.exe`
- **Linux** : `build/bin/Explorateur S3`

---

## Intégration Continue (GitHub Actions)

Le workflow `.github/workflows/release.yml` compile automatiquement l'application pour :
- **macOS Universel** (Apple Silicon + Intel x86_64, empaqueté en `.zip` avec signature ad-hoc)
- **Windows x64** (empaqueté en `.zip`)
- **Linux x64** (empaqueté en `.tar.gz`)

Pour publier une nouvelle version :
```bash
git tag v2.0.0
git push origin v2.0.0
```
La release GitHub sera automatiquement créée avec les archives prêtes à l'emploi.

---

## Emplacement des profils

Les profils de connexion sont enregistrés aux emplacements standards du système :

| Système | Emplacement |
|---|---|
| macOS | `~/Library/Application Support/fr.explorateur-s3.app/profiles.json` |
| Windows | `%LOCALAPPDATA%\Explorateur S3\profiles.json` |
| Linux | `~/.config/explorateur-s3/profiles.json` |

### Mode portable

Pour rendre l'application totalement autonome sur une clé USB :
- **macOS** : créez un dossier nommé `explorateur-s3-portable-data` à côté de `Explorateur S3.app`.
- **Windows / Linux** : créez un dossier nommé `data` à côté de l'exécutable.

L'application y sauvegardera ses profils sans toucher au système hôte.

---

## Licence

Open Source - Licence MIT

# Explorateur S3

Client de bureau pour stockages compatibles S3 (Ceph, MinIO, Dell ECS, AWS…).

## Lancer depuis les sources

```
pip install -r requirements.txt
python s3_explorer.py
```

`s3_explorer.py` et `s3_explorer_icons.py` doivent rester dans le même dossier.

## Construire l'application

Toute la construction passe par `build.py` (PyInstaller), en local comme en CI.
PyInstaller ne fait pas de compilation croisée : chaque système se construit sur lui-même.

| Système | En local | Résultat dans `dist/` |
|---|---|---|
| Windows | double-clic sur `build_windows.bat` | `Explorateur S3\` + `Explorateur-S3-<version>-windows-x64.zip` |
| macOS | `bash build_macos.sh` | `Explorateur S3.app` + `Explorateur-S3-<version>-macos-arm64.zip` |
| Linux | `python build.py` (dans un venv) | `Explorateur S3/` + `Explorateur-S3-<version>-linux-x64.tar.gz` |

Les scripts acceptent un numéro de version : `build_windows.bat --version 1.2.0`.

L'application ne s'installe pas : sous Windows on décompresse le dossier n'importe où et on lance
le .exe ; sur Mac on glisse le .app dans Applications.

## Releases automatiques (CI)

Pousser un tag de version déclenche la construction sur chaque système puis la publication
d'une release avec les archives :

```
git tag v1.2.0
git push origin v1.2.0
```

| Plateforme | Fichier | Systèmes construits |
|---|---|---|
| GitHub | `.github/workflows/release.yml` | Windows x64, macOS Apple Silicon, macOS Intel, Linux x64 |
| GitLab | `.gitlab-ci.yml` | Linux x64, Windows x64 ; macOS seulement avec un forfait Premium/Ultimate (variable `MACOS_BUILD=true`) |

Pour un simple essai sans release : GitHub → onglet *Actions* → *Build & Release* → *Run workflow* ;
GitLab → *Build › Pipelines* → *Run pipeline*. Les archives sont dans les artefacts.

Sur GitLab, le tag doit être au format `vX.Y.Z` (exigence du registre de paquets génériques).

## Où sont enregistrés les comptes

Aux emplacements standard de chaque système :

| Système | Dossier |
|---|---|
| macOS | `~/Library/Application Support/fr.explorateur-s3.app/profiles.json` |
| Windows | `%LOCALAPPDATA%\Explorateur S3\profiles.json` |
| Linux | `~/.config/explorateur-s3/profiles.json` |

Un ancien fichier `~/.s3_explorer_profiles.json` (prototype) est déplacé automatiquement au premier lancement.

**Attention :** les clés S3 y sont enregistrées en clair (fichier lisible par votre seul compte utilisateur).

## Mode portable (facultatif)

Sur le modèle de VS Code, pour emporter l'application **avec** ses comptes (clé USB…),
créez vous-même ce dossier vide :

- Windows / Linux : un dossier `data` **dans** le dossier de l'application (à côté du .exe) ;
- macOS : un dossier `explorateur-s3-portable-data` **à côté** de `Explorateur S3.app`.

Les comptes y sont alors enregistrés. Une clé USB perdue donne accès à ces comptes.

## Premier lancement d'une app non signée

- **Windows** : SmartScreen affiche « Windows a protégé votre ordinateur » → *Informations
  complémentaires* → *Exécuter quand même*.
- **macOS** : après décompression, une seule fois dans le Terminal :
  `xattr -dr com.apple.quarantine "Explorateur S3.app"`
  (indispensable aussi pour le mode portable : sinon macOS lance l'app depuis un dossier temporaire
  et ne trouve pas le dossier de données).

## Licences

Icônes : Lucide (https://lucide.dev), licence ISC — voir l'en-tête de `s3_explorer_icons.py`.

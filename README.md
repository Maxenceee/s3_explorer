# Explorateur S3

Client de bureau pour stockages compatibles S3 (Ceph, MinIO, Dell ECS, AWS…).

## Lancer depuis les sources

```
pip install -r requirements.txt
python s3_explorer.py
```

`s3_explorer.py` et `s3_explorer_icons.py` doivent rester dans le même dossier.

## Construire l'application portable

La construction se fait **sur chaque système** : un .exe se construit sous Windows, un .app sous macOS.

| Système | Commande | Résultat |
|---|---|---|
| Windows | double-clic sur `build_windows.bat` | `dist\Explorateur S3\` (avec `Explorateur S3.exe`) et `dist\Explorateur-S3-Windows.zip` |
| macOS | `bash build_macos.sh` dans le Terminal | `dist/Explorateur S3.app` et `dist/Explorateur-S3-macOS.zip` |

Prérequis : Python 3.10 ou plus récent. Sur Mac, de préférence celui de python.org (il inclut Tkinter).

L'application ne s'installe pas : sous Windows on décompresse le dossier n'importe où et on lance
le .exe ; sur Mac on glisse le .app dans Applications.

> **Exécutable prêt à l'emploi :** une version déjà compilée est disponible dans le dossier partagé `Y:\PFSF\PROJETS\ZZZ Dossier Equipe Technique\Explorateur S3`.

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

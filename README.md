# Explorateur S3

Client de bureau pour stockages compatibles S3 (Ceph, MinIO, Dell ECS, AWS…).

## Lancer depuis les sources

```bash
pip install -r requirements.txt
python s3_explorer.py
```

`s3_explorer.py` et `s3_explorer_icons.py` doivent rester dans le même dossier.

## Construire l'application

Toute la construction passe par `build.py`, qui utilise **Nuitka**, en local comme en CI.
Nuitka compile le code Python en C puis en binaire natif. Contrairement à PyInstaller, il n'y a
ni interpréteur extrait dans un dossier temporaire au lancement, ni « stub » auto-décompressant :
c'est ce schéma d'extraction-puis-exécution que les antivirus heuristiques signalent. Le résultat
est donc bien moins souvent bloqué (sans garantie : une passerelle d'entreprise peut toujours
le refuser).

Nuitka ne fait **pas** de compilation croisée : chaque système se construit sur lui-même.

| Système | En local | Résultat dans `dist/` |
|---|---|---|
| Windows | double-clic sur `build_windows.bat` | `Explorateur S3\` + `Explorateur-S3-<version>-windows-x64.zip` |
| macOS | `bash build_macos.sh` | `Explorateur S3.app` + `Explorateur-S3-<version>-macos-arm64.zip` |
| Linux | `python build.py` (dans un venv) | `Explorateur S3/` + `Explorateur-S3-<version>-linux-x64.tar.gz` |

Les scripts acceptent un numéro de version : `build_windows.bat --version 1.2.0`.

L'application ne s'installe pas : sous Windows on décompresse le dossier n'importe où et on lance
le `.exe` ; sur Mac on glisse le `.app` dans Applications.

> ⏱️ **La compilation est longue.** Nuitka génère et compile du code C : comptez **plusieurs
> minutes** par système, et parfois **plus de dix minutes** à la première exécution. L'étape de
> compilation peut sembler figée (le compilateur travaille sans afficher grand-chose) : c'est
> normal, ne l'interrompez pas. Les builds suivants sont plus rapides grâce au cache du
> compilateur (réutilisé en local, et conservé d'un run à l'autre en CI).

### Prérequis

- **Python 3.10 ou plus récent.** Sur Mac, de préférence celui de [python.org](https://www.python.org/downloads/macos/) (il inclut Tkinter ; sinon `brew install python-tk`).
- **Un compilateur C**, déjà présent sur les machines de CI et généralement sur un poste de dev :
  - Windows : MSVC (Visual Studio Build Tools). À défaut, Nuitka télécharge MinGW tout seul.
  - macOS : clang (outils en ligne de commande Xcode, `xcode-select --install`).
  - Linux : gcc.
- **Linux uniquement :** `patchelf` (`sudo apt-get install -y patchelf`), requis par Nuitka en mode dossier. Windows et macOS n'en ont pas besoin.

### Ce que fait `build.py`, étape par étape

1. Détecte le système et l'architecture (ex. `windows-x64`, `macos-arm64`).
2. Lance Nuitka en mode `--standalone` (un dossier autonome). **Jamais `--onefile`** : le fichier unique de Nuitka recrée un stub auto-extractible qui déclenche les mêmes faux positifs antivirus.
3. Embarque ce que Nuitka ne détecte pas tout seul : les thèmes et polices de customtkinter, **les modèles de services de botocore** (indispensables à boto3 pour se connecter en S3), les certificats de certifi, le glisser-déposer de tkinterdnd2, et le dossier `assets` (icônes).
4. Intègre l'icône et les métadonnées de version (éditeur, description, copyright).
5. Renomme la sortie en `Explorateur S3` / `Explorateur S3.app` et produit l'archive compressée.

## Releases automatiques (CI)

Pousser un tag de version construit l'app sur chaque système puis publie une release avec les archives :

```bash
git tag v1.2.0
git push origin v1.2.0
```

| Plateforme | Fichier | Systèmes construits |
|---|---|---|
| GitHub | `.github/workflows/release.yml` | Windows x64, macOS Apple Silicon, macOS Intel, Linux x64 |
| GitLab | `.gitlab-ci.yml` | Linux x64, Windows x64 ; macOS seulement avec un forfait Premium/Ultimate (variable `MACOS_BUILD=true`) |

Essai sans release : GitHub → onglet *Actions* → *Build & Release* → *Run workflow* ; GitLab →
*Build › Pipelines* → *Run pipeline*. Les archives sont dans les artefacts du run.

Sur GitLab, le tag doit être au format `vX.Y.Z` (exigence du registre de paquets génériques).

> Les workflows installent Nuitka explicitement, donc le build fonctionne même si
> `requirements.txt` n'a pas encore été mis à jour.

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

- Windows / Linux : un dossier `data` **dans** le dossier de l'application (à côté du `.exe`) ;
- macOS : un dossier `explorateur-s3-portable-data` **à côté** de `Explorateur S3.app`.

Les comptes y sont alors enregistrés. Une clé USB perdue donne accès à ces comptes.

## Premier lancement d'une app non signée

- **Windows** : SmartScreen affiche « Windows a protégé votre ordinateur » → *Informations
  complémentaires* → *Exécuter quand même*.
- **macOS** : après décompression, une seule fois dans le Terminal :
  `xattr -dr com.apple.quarantine "Explorateur S3.app"`
  (indispensable aussi pour le mode portable : sinon macOS lance l'app depuis un dossier temporaire
  et ne trouve pas le dossier de données).

Signer l'application supprime ces avertissements, mais demande un certificat payant (Apple
Developer pour macOS, certificat de signature de code pour Windows).

## Licences

Icônes : Lucide (https://lucide.dev), licence ISC — voir l'en-tête de `s3_explorer_icons.py`.

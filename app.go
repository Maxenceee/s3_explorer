package main

import (
	"context"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"time"

	wailsruntime "github.com/wailsapp/wails/v2/pkg/runtime"

	"s3-explorer/internal/config"
	"s3-explorer/internal/models"
	"s3-explorer/internal/preview"
	"s3-explorer/internal/s3client"
	"s3-explorer/internal/tasks"
)

// App struct
type App struct {
	ctx          context.Context
	profileStore *config.ProfileStore
	taskManager  *tasks.Manager
	client       *s3client.Client
	currentProf  string
	clientMu     sync.RWMutex
}

// NewApp creates a new App application struct
func NewApp() *App {
	store, _ := config.NewProfileStore()
	app := &App{
		profileStore: store,
	}
	app.taskManager = tasks.NewManager(func(taskInfos []models.TaskInfo) {
		if app.ctx != nil {
			wailsruntime.EventsEmit(app.ctx, "tasks:update", taskInfos)
		}
	})
	return app
}

// startup is called when the app starts.
func (a *App) startup(ctx context.Context) {
	a.ctx = ctx

	// Gestion du drag and drop natif de fichiers sur la fenêtre Wails
	wailsruntime.OnFileDrop(ctx, func(x, y int, paths []string) {
		if len(paths) > 0 {
			wailsruntime.EventsEmit(ctx, "app:filedrop", map[string]interface{}{
				"x":     x,
				"y":     y,
				"paths": paths,
			})
		}
	})

	// Initialiser le client sur le dernier profil si disponible
	data := a.profileStore.GetData()
	if data.LastProfile != nil && *data.LastProfile != "" {
		_ = a.SelectProfile(*data.LastProfile)
	}
}

// --- Gestion des profils -----------------------------------------------------------------

// GetStoreData renvoie l'ensemble des profils et l'état de l'UI.
func (a *App) GetStoreData() config.StoreData {
	return a.profileStore.GetData()
}

// SaveProfile enregistre ou met à jour un profil.
func (a *App) SaveProfile(name, rawCfg string, verifySSL bool) error {
	creds, err := config.ParseS3CfgContent(rawCfg)
	if err != nil {
		return fmt.Errorf("configuration invalide : %w", err)
	}
	_ = creds

	p := config.Profile{
		RawCfg:    rawCfg,
		VerifySSL: verifySSL,
	}
	if err := a.profileStore.SetProfile(name, p); err != nil {
		return err
	}
	a.clientMu.RLock()
	isCurrent := a.currentProf == name
	a.clientMu.RUnlock()
	if isCurrent {
		return a.SelectProfile(name)
	}
	return nil
}

// Disconnect déconnecte le profil actif.
func (a *App) Disconnect() error {
	a.clientMu.Lock()
	a.client = nil
	a.currentProf = ""
	a.clientMu.Unlock()
	_ = a.profileStore.SetLastProfile("")
	return nil
}

// DeleteProfile supprime un profil.
func (a *App) DeleteProfile(name string) error {
	a.clientMu.Lock()
	if a.currentProf == name {
		a.client = nil
		a.currentProf = ""
	}
	a.clientMu.Unlock()
	return a.profileStore.DeleteProfile(name)
}

// SelectProfile active le profil donné et crée le client S3.
func (a *App) SelectProfile(name string) error {
	data := a.profileStore.GetData()
	p, ok := data.Profiles[name]
	if !ok {
		return fmt.Errorf("profil introuvable : %s", name)
	}

	creds, err := config.ParseS3CfgContent(p.RawCfg)
	if err != nil {
		return fmt.Errorf("erreur de configuration : %w", err)
	}

	client, err := s3client.NewClient(creds, p.VerifySSL)
	if err != nil {
		return fmt.Errorf("impossible de créer le client S3 : %w", err)
	}

	a.clientMu.Lock()
	a.client = client
	a.currentProf = name
	a.clientMu.Unlock()

	_ = a.profileStore.SetLastProfile(name)
	return nil
}

// SetLastBucket sauvegarde le dernier bucket visité pour un profil.
func (a *App) SetLastBucket(profileName, bucket string) error {
	return a.profileStore.SetLastBucket(profileName, bucket)
}

// SaveUIState enregistre l'état visuel de l'interface (thème, largeurs des panneaux, etc.).
func (a *App) SaveUIState(ui config.UIState) error {
	return a.profileStore.SetUI(ui)
}

// TestConnection teste une configuration brute sans l'enregistrer.
func (a *App) TestConnection(rawCfg string, verifySSL bool) error {
	creds, err := config.ParseS3CfgContent(rawCfg)
	if err != nil {
		return fmt.Errorf("syntaxe .s3cfg invalide : %w", err)
	}

	client, err := s3client.NewClient(creds, verifySSL)
	if err != nil {
		return fmt.Errorf("initialisation échouée : %w", err)
	}

	ctx, cancel := context.WithTimeout(context.Background(), 7*time.Second)
	defer cancel()

	_, err = client.ListBuckets(ctx)
	if err != nil {
		return fmt.Errorf("connexion échouée : %s", s3client.FriendlyError(err))
	}
	return nil
}

// ParseS3Cfg analyse le texte d'un .s3cfg.
func (a *App) ParseS3Cfg(content string) (config.Credentials, error) {
	return config.ParseS3CfgContent(content)
}

// BuildS3Cfg génère le texte d'un .s3cfg à partir de champs structurés.
func (a *App) BuildS3Cfg(creds config.Credentials) string {
	return config.BuildS3Cfg(creds)
}

func (a *App) getClient() (*s3client.Client, error) {
	a.clientMu.RLock()
	defer a.clientMu.RUnlock()
	if a.client == nil {
		return nil, fmt.Errorf("aucun profil S3 connecté")
	}
	return a.client, nil
}

// --- Opérations S3 -----------------------------------------------------------------------

// ListBuckets récupère la liste des buckets du compte actif.
func (a *App) ListBuckets() ([]models.BucketInfo, error) {
	client, err := a.getClient()
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	buckets, err := client.ListBuckets(ctx)
	if err != nil {
		return nil, fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	return buckets, nil
}

// CreateBucket crée un bucket.
func (a *App) CreateBucket(bucketName string) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	err = client.CreateBucket(ctx, bucketName)
	if err != nil {
		return fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	return nil
}

// DeleteBucket supprime un bucket vide.
func (a *App) DeleteBucket(bucketName string) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	err = client.DeleteBucket(ctx, bucketName)
	if err != nil {
		return fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	return nil
}

// ListObjects liste les éléments du bucket au préfixe spécifié.
func (a *App) ListObjects(bucket, prefix string) ([]models.Item, error) {
	client, err := a.getClient()
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()

	items, err := client.ListObjects(ctx, bucket, prefix)
	if err != nil {
		return nil, fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	if items == nil {
		items = make([]models.Item, 0)
	}
	return items, nil
}

// GetPreview renvoie l'aperçu texte/image/métadonnées pour un élément.
func (a *App) GetPreview(bucket string, item models.Item) models.PreviewResult {
	client, err := a.getClient()
	if err != nil {
		return models.PreviewResult{
			Kind:    "none",
			Message: "Aucun client actif",
		}
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()

	return preview.FetchPreview(ctx, client, bucket, item)
}

// CalculateFolderSize calcule récursivement la taille d'un dossier.
func (a *App) CalculateFolderSize(bucket, prefix string) (models.FolderStats, error) {
	client, err := a.getClient()
	if err != nil {
		return models.FolderStats{}, err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 60*time.Second)
	defer cancel()

	totalSize, count, err := client.CalculateFolderSize(ctx, bucket, prefix)
	if err != nil {
		return models.FolderStats{}, fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	return models.FolderStats{
		TotalSize:  totalSize,
		FileCount:  count,
		InProgress: false,
	}, nil
}

// GetPresignedURL génère une URL de partage valable 7 jours.
func (a *App) GetPresignedURL(bucket, key string) (string, error) {
	client, err := a.getClient()
	if err != nil {
		return "", err
	}
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()

	url, err := client.GeneratePresignedURL(ctx, bucket, key, 7*24*time.Hour)
	if err != nil {
		return "", fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	return url, nil
}

// CreateFolder crée un dossier virtuel (clé terminée par '/') dans S3.
func (a *App) CreateFolder(bucket, prefix, name string) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	if strings.Contains(name, "/") {
		return fmt.Errorf("le nom du dossier ne peut pas contenir '/'")
	}

	key := fmt.Sprintf("%s%s/", prefix, name)
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	defer cancel()

	err = client.PutObject(ctx, bucket, key, strings.NewReader(""), 0, "application/x-directory")
	if err != nil {
		return fmt.Errorf("%s", s3client.FriendlyError(err))
	}
	return nil
}

// RenameObject renomme un fichier ou un dossier (avec sous-arborescence complète).
func (a *App) RenameObject(bucket, oldKey, newName string) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	cleanNewName := strings.Trim(newName, "/ \t\r\n")
	if cleanNewName == "" {
		return fmt.Errorf("le nouveau nom ne peut pas être vide")
	}
	if strings.Contains(cleanNewName, "/") {
		return fmt.Errorf("le nom ne peut pas contenir '/'")
	}

	isFolder := strings.HasSuffix(oldKey, "/")
	parts := strings.Split(strings.TrimSuffix(oldKey, "/"), "/")
	parts[len(parts)-1] = cleanNewName
	newKey := strings.Join(parts, "/")
	if isFolder {
		newKey += "/"
	}

	if newKey == oldKey {
		return nil
	}

	rawBaseName := filepath.Base(strings.TrimSuffix(oldKey, "/"))
	label := fmt.Sprintf("Renommer « %s »", rawBaseName)

	a.taskManager.Submit(label, func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		if !isFolder {
			report("Copie vers le nouveau nom…", 0.3, 0, 0)
			if err := client.CopyObject(ctx, bucket, oldKey, bucket, newKey); err != nil {
				return "", fmt.Errorf("échec de la copie : %s", s3client.FriendlyError(err))
			}
			report("Suppression de l'original…", 0.8, 0, 0)
			if err := client.DeleteObject(ctx, bucket, oldKey); err != nil {
				return "", fmt.Errorf("échec de la suppression : %s", s3client.FriendlyError(err))
			}
			return fmt.Sprintf("Renommé en « %s »", cleanNewName), nil
		}

		// Renommage récursif pour un dossier
		report("Inventaire du dossier…", 0.05, 0, 0)
		keys, err := client.ListAllKeysInPrefix(ctx, bucket, oldKey)
		if err != nil {
			return "", fmt.Errorf("erreur inventaire : %s", s3client.FriendlyError(err))
		}

		// Si dossier vide (aucun objet contenu)
		if len(keys) == 0 {
			if err := client.PutObject(ctx, bucket, newKey, strings.NewReader(""), 0, "application/x-directory"); err != nil {
				return "", fmt.Errorf("erreur création du dossier : %s", s3client.FriendlyError(err))
			}
			_ = client.DeleteObject(ctx, bucket, oldKey)
			return fmt.Sprintf("Dossier renommé en « %s »", cleanNewName), nil
		}

		total := len(keys)
		for i, k := range keys {
			rel := strings.TrimPrefix(k, oldKey)
			destKey := newKey + rel
			report(fmt.Sprintf("Copie %d/%d : %s…", i+1, total, rel), float64(i)/float64(total*2), int64(i), int64(total))
			if err := client.CopyObject(ctx, bucket, k, bucket, destKey); err != nil {
				return "", fmt.Errorf("erreur copie de « %s » : %s", k, s3client.FriendlyError(err))
			}
		}

		report("Suppression des anciens objets…", 0.6, 0, 0)
		err = client.DeleteObjects(ctx, bucket, keys, func(done, tot int) {
			prog := 0.5 + 0.5*(float64(done)/float64(tot))
			report(fmt.Sprintf("Nettoyage : %d/%d supprimés", done, tot), prog, int64(done), int64(tot))
		})
		if err != nil {
			return "", fmt.Errorf("erreur suppression : %s", s3client.FriendlyError(err))
		}

		// Supprimer le marqueur éventuel
		_ = client.DeleteObject(ctx, bucket, oldKey)

		return fmt.Sprintf("Dossier « %s » renommé en « %s » (%d élément(s))", rawBaseName, cleanNewName, total), nil
	})

	return nil
}

// DeleteItems supprime un ou plusieurs fichiers / dossiers récursivement.
func (a *App) DeleteItems(bucket string, items []models.Item) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	if len(items) == 0 {
		return nil
	}

	label := fmt.Sprintf("Supprimer « %s »", items[0].Name)
	if len(items) > 1 {
		label = fmt.Sprintf("Supprimer %d éléments", len(items))
	}

	a.taskManager.Submit(label, func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		var allKeys []string
		for _, it := range items {
			if it.Type == "file" {
				allKeys = append(allKeys, it.Key)
			} else {
				report(fmt.Sprintf("Inventaire de « %s »…", it.Name), -1, 0, 0)
				keys, err := client.ListAllKeysInPrefix(ctx, bucket, it.Key)
				if err != nil {
					return "", fmt.Errorf("erreur inventaire : %s", s3client.FriendlyError(err))
				}
				allKeys = append(allKeys, keys...)
			}
		}

		total := len(allKeys)
		if total == 0 {
			return "Rien à supprimer", nil
		}

		report(fmt.Sprintf("Suppression de %d élément(s)…", total), 0.05, 0, 0)
		err := client.DeleteObjects(ctx, bucket, allKeys, func(done, tot int) {
			prog := float64(done) / float64(tot)
			report(fmt.Sprintf("%d sur %d supprimé(s)", done, tot), prog, int64(done), int64(tot))
		})
		if err != nil {
			return "", fmt.Errorf("%s", s3client.FriendlyError(err))
		}
		return fmt.Sprintf("%d élément(s) supprimé(s)", total), nil
	})

	return nil
}

// OpenTemp télécharge temporairement le fichier et l'ouvre avec l'application native par défaut de l'OS.
func (a *App) OpenTemp(bucket string, item models.Item) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}

	tempDir := filepath.Join(os.TempDir(), "explorateur-s3")
	_ = os.MkdirAll(tempDir, 0755)
	destPath := filepath.Join(tempDir, item.Name)

	label := fmt.Sprintf("Ouverture de « %s »", item.Name)
	a.taskManager.Submit(label, func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		report("Téléchargement temporaire…", -1, 0, item.Size)
		err := client.DownloadFile(ctx, bucket, item.Key, destPath, func(n int64) {
			report("Téléchargement…", -1, n, item.Size)
		})
		if err != nil {
			return "", fmt.Errorf("échec téléchargement : %s", s3client.FriendlyError(err))
		}

		// Ouvrir avec le gestionnaire natif
		var cmd *exec.Cmd
		switch runtime.GOOS {
		case "darwin":
			cmd = exec.Command("open", destPath)
		case "windows":
			cmd = exec.Command("cmd", "/c", "start", "", destPath)
		default:
			cmd = exec.Command("xdg-open", destPath)
		}
		if err := cmd.Start(); err != nil {
			return "", fmt.Errorf("impossible d'ouvrir le fichier : %w", err)
		}
		return fmt.Sprintf("« %s » ouvert", item.Name), nil
	})

	return nil
}

// --- Dialogues natifs & Transferts --------------------------------------------------------

// SelectFilesDialog ouvre la boîte de dialogue native pour sélectionner un ou plusieurs fichiers.
func (a *App) SelectFilesDialog() ([]string, error) {
	return wailsruntime.OpenMultipleFilesDialog(a.ctx, wailsruntime.OpenDialogOptions{
		Title: "Sélectionner des fichiers à importer",
	})
}

// SelectFolderDialog ouvre la boîte de dialogue native pour sélectionner un dossier à importer.
func (a *App) SelectFolderDialog() (string, error) {
	return wailsruntime.OpenDirectoryDialog(a.ctx, wailsruntime.OpenDialogOptions{
		Title: "Sélectionner un dossier à importer",
	})
}

// SelectDestinationDialog ouvre la boîte de dialogue pour choisir le dossier de destination d'un téléchargement.
func (a *App) SelectDestinationDialog() (string, error) {
	return wailsruntime.OpenDirectoryDialog(a.ctx, wailsruntime.OpenDialogOptions{
		Title: "Choisir le dossier de destination",
	})
}

// UploadPaths prend une liste de chemins locaux (fichiers ou dossiers) et les envoie sur S3 au préfixe donné.
func (a *App) UploadPaths(bucket, prefix string, paths []string) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	if len(paths) == 0 {
		return nil
	}

	label := fmt.Sprintf("Import de %d élément(s)", len(paths))
	if len(paths) == 1 {
		label = fmt.Sprintf("Import de « %s »", filepath.Base(paths[0]))
	}

	a.taskManager.Submit(label, func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		type uploadItem struct {
			localPath string
			s3Key     string
			size      int64
		}

		var queue []uploadItem
		var totalBytes int64

		report("Préparation des fichiers…", -1, 0, 0)
		for _, p := range paths {
			fi, err := os.Stat(p)
			if err != nil {
				continue
			}
			if !fi.IsDir() {
				key := fmt.Sprintf("%s%s", prefix, filepath.Base(p))
				queue = append(queue, uploadItem{
					localPath: p,
					s3Key:     key,
					size:      fi.Size(),
				})
				totalBytes += fi.Size()
			} else {
				baseDirName := filepath.Base(p)
				hasFiles := false
				_ = filepath.WalkDir(p, func(currPath string, d fs.DirEntry, err error) error {
					if err != nil || d.IsDir() {
						return nil
					}
					hasFiles = true
					info, err := d.Info()
					if err != nil {
						return nil
					}
					rel, _ := filepath.Rel(p, currPath)
					rel = filepath.ToSlash(rel)
					key := fmt.Sprintf("%s%s/%s", prefix, baseDirName, rel)
					queue = append(queue, uploadItem{
						localPath: currPath,
						s3Key:     key,
						size:      info.Size(),
					})
					totalBytes += info.Size()
					return nil
				})
				if !hasFiles {
					dirKey := fmt.Sprintf("%s%s/", prefix, baseDirName)
					_ = client.PutObject(ctx, bucket, dirKey, strings.NewReader(""), 0, "application/x-directory")
				}
			}
		}

		var transferredBytes int64
		var mu sync.Mutex

		for idx, item := range queue {
			select {
			case <-ctx.Done():
				return "", ctx.Err()
			default:
			}

			fileName := filepath.Base(item.localPath)
			err := client.UploadFile(ctx, bucket, item.s3Key, item.localPath, func(n int64) {
				mu.Lock()
				transferredBytes += n
				curr := transferredBytes
				mu.Unlock()

				prog := float64(curr) / float64(totalBytes)
				if totalBytes == 0 {
					prog = 1.0
				}
				report(fmt.Sprintf("%s (%d/%d)", fileName, idx+1, len(queue)), prog, curr, totalBytes)
			})
			if err != nil {
				return "", fmt.Errorf("erreur lors de l'envoi de %s : %s", fileName, s3client.FriendlyError(err))
			}
		}

		return fmt.Sprintf("%d fichier(s) importé(s)", len(queue)), nil
	})

	return nil
}

// DownloadItems télécharge une sélection de fichiers et dossiers vers un répertoire local.
func (a *App) DownloadItems(bucket string, items []models.Item, destDir string) error {
	client, err := a.getClient()
	if err != nil {
		return err
	}
	if len(items) == 0 {
		return nil
	}

	label := fmt.Sprintf("Téléchargement de %d élément(s)", len(items))
	if len(items) == 1 {
		label = fmt.Sprintf("Téléchargement de « %s »", items[0].Name)
	}

	a.taskManager.Submit(label, func(ctx context.Context, report func(detail string, progress float64, doneBytes, totalBytes int64)) (string, error) {
		type dlItem struct {
			s3Key     string
			localPath string
			size      int64
		}

		var queue []dlItem
		var totalBytes int64

		report("Inventaire des éléments à télécharger…", -1, 0, 0)
		for _, it := range items {
			if it.Type == "file" {
				localFile := filepath.Join(destDir, it.Name)
				queue = append(queue, dlItem{
					s3Key:     it.Key,
					localPath: localFile,
					size:      it.Size,
				})
				totalBytes += it.Size
			} else {
				keys, err := client.ListAllKeysInPrefix(ctx, bucket, it.Key)
				if err != nil {
					return "", fmt.Errorf("erreur inventaire : %s", s3client.FriendlyError(err))
				}
				for _, k := range keys {
					rel := strings.TrimPrefix(k, it.Key)
					localFile := filepath.Join(destDir, it.Name, filepath.FromSlash(rel))
					head, _ := client.HeadObject(ctx, bucket, k)
					var sz int64
					if head != nil && head.ContentLength != nil {
						sz = *head.ContentLength
					}
					queue = append(queue, dlItem{
						s3Key:     k,
						localPath: localFile,
						size:      sz,
					})
					totalBytes += sz
				}
			}
		}

		var transferredBytes int64
		var mu sync.Mutex

		for idx, item := range queue {
			select {
			case <-ctx.Done():
				return "", ctx.Err()
			default:
			}

			fileName := filepath.Base(item.localPath)
			err := client.DownloadFile(ctx, bucket, item.s3Key, item.localPath, func(n int64) {
				mu.Lock()
				transferredBytes += n
				curr := transferredBytes
				mu.Unlock()

				prog := float64(curr) / float64(totalBytes)
				if totalBytes == 0 {
					prog = 1.0
				}
				report(fmt.Sprintf("%s (%d/%d)", fileName, idx+1, len(queue)), prog, curr, totalBytes)
			})
			if err != nil {
				return "", fmt.Errorf("erreur téléchargement de %s : %s", fileName, s3client.FriendlyError(err))
			}
		}

		return fmt.Sprintf("%d fichier(s) téléchargé(s)", len(queue)), nil
	})

	return nil
}

// --- File de tâches ----------------------------------------------------------------------

// GetTasks renvoie la liste des tâches actives et récentes.
func (a *App) GetTasks() []models.TaskInfo {
	return a.taskManager.GetTasksInfo()
}

// CancelTask annule une tâche par son ID.
func (a *App) CancelTask(id string) {
	a.taskManager.CancelTask(id)
}

// ClearFinishedTasks supprime les tâches terminées.
func (a *App) ClearFinishedTasks() {
	a.taskManager.ClearFinished()
}

// HasRunningTasks indique si des tâches sont actuellement en cours d'exécution.
func (a *App) HasRunningTasks() bool {
	return a.taskManager.RunningTaskCount() > 0
}

// beforeClose est appelé par Wails avant la fermeture de l'application (croix rouge, Cmd+Q, Alt+F4).
// Retourne true pour empêcher la fermeture, false pour autoriser la fermeture.
func (a *App) beforeClose(ctx context.Context) (prevent bool) {
	runningCount := a.taskManager.RunningTaskCount()

	// Seuls les transferts ou tâches activement en cours d'exécution bloquent la fermeture
	if runningCount > 0 {
		var msg string
		if runningCount == 1 {
			msg = "Un transfert ou une tâche est actuellement en cours d'exécution.\n\nSi vous quittez maintenant, cette opération sera interrompue.\nVoulez-vous vraiment quitter l'application ?"
		} else {
			msg = fmt.Sprintf("%d transferts ou tâches sont actuellement en cours d'exécution.\n\nSi vous quittez maintenant, ces opérations seront interrompues.\nVoulez-vous vraiment quitter l'application ?", runningCount)
		}

		resp, err := wailsruntime.MessageDialog(ctx, wailsruntime.MessageDialogOptions{
			Type:          wailsruntime.QuestionDialog,
			Title:         "Transferts en cours",
			Message:       msg,
			Buttons:       []string{"Quitter", "Continuer l'exécution"},
			DefaultButton: "Continuer l'exécution",
			CancelButton:  "Continuer l'exécution",
		})
		if err != nil || resp != "Quitter" {
			return true // Empêche la fermeture de l'application
		}
		a.taskManager.CancelAll()
		return false
	}

	return false
}

// ServeHTTP gère les requêtes HTTP personnalisées de l'AssetServer Wails
// (streaming de prévisualisations vidéo, audio, PDF et images).
func (a *App) ServeHTTP(rw http.ResponseWriter, req *http.Request) {
	if strings.HasPrefix(req.URL.Path, "/api/preview") {
		a.handlePreviewStream(rw, req)
		return
	}
	http.NotFound(rw, req)
}

func (a *App) handlePreviewStream(rw http.ResponseWriter, req *http.Request) {
	bucket := req.URL.Query().Get("bucket")
	key := req.URL.Query().Get("key")

	if bucket == "" || key == "" {
		http.Error(rw, "Paramètres 'bucket' et 'key' requis", http.StatusBadRequest)
		return
	}

	client, err := a.getClient()
	if err != nil || client == nil {
		http.Error(rw, "Aucun client S3 actif", http.StatusServiceUnavailable)
		return
	}

	detectedCtype := preview.DetectMimeType(key)
	if detectedCtype == "" {
		detectedCtype = "application/octet-stream"
	}

	// Tenter une redirection HTTP 307 vers l'URL présignée directe :
	// Permet au navigateur et au moteur multimédia natif de streamer directement
	// depuis S3 à pleine vitesse sans passer par les goulets d'étranglement IPC de la WebView.
	if presignedURL, err := client.GeneratePresignedPreviewURL(req.Context(), bucket, key, detectedCtype, 2*time.Hour); err == nil && presignedURL != "" {
		http.Redirect(rw, req, presignedURL, http.StatusTemporaryRedirect)
		return
	}

	ext := strings.ToLower(filepath.Ext(key))

	detectContentType := func(serverCtype string) string {
		if serverCtype != "" && serverCtype != "application/octet-stream" && serverCtype != "binary/octet-stream" {
			return serverCtype
		}
		switch ext {
		case ".pdf":
			return "application/pdf"
		case ".mp4", ".m4v":
			return "video/mp4"
		case ".webm":
			return "video/webm"
		case ".mov":
			return "video/quicktime"
		case ".ogv":
			return "video/ogg"
		case ".mp3":
			return "audio/mpeg"
		case ".wav":
			return "audio/wav"
		case ".ogg":
			return "audio/ogg"
		case ".flac":
			return "audio/flac"
		case ".m4a":
			return "audio/mp4"
		case ".aac":
			return "audio/aac"
		case ".png":
			return "image/png"
		case ".jpg", ".jpeg":
			return "image/jpeg"
		case ".webp":
			return "image/webp"
		case ".gif":
			return "image/gif"
		case ".svg":
			return "image/svg+xml"
		default:
			return "application/octet-stream"
		}
	}

	if req.Method == http.MethodHead {
		head, err := client.HeadObject(req.Context(), bucket, key)
		if err != nil {
			http.Error(rw, s3client.FriendlyError(err), http.StatusNotFound)
			return
		}

		serverCtype := ""
		if head.ContentType != nil {
			serverCtype = *head.ContentType
		}
		rw.Header().Set("Content-Type", detectContentType(serverCtype))
		rw.Header().Set("Accept-Ranges", "bytes")
		filename := filepath.Base(key)
		rw.Header().Set("Content-Disposition", fmt.Sprintf("inline; filename=%q", filename))
		if head.ContentLength != nil {
			rw.Header().Set("Content-Length", strconv.FormatInt(*head.ContentLength, 10))
		}
		rw.WriteHeader(http.StatusOK)
		return
	}

	byteRange := req.Header.Get("Range")
	out, err := client.GetObjectStream(req.Context(), bucket, key, byteRange)
	if err != nil {
		http.Error(rw, s3client.FriendlyError(err), http.StatusInternalServerError)
		return
	}
	defer out.Body.Close()

	serverCtype := ""
	if out.ContentType != nil {
		serverCtype = *out.ContentType
	}
	rw.Header().Set("Content-Type", detectContentType(serverCtype))
	rw.Header().Set("Accept-Ranges", "bytes")
	filename := filepath.Base(key)
	rw.Header().Set("Content-Disposition", fmt.Sprintf("inline; filename=%q", filename))

	if out.ContentRange != nil && *out.ContentRange != "" {
		rw.Header().Set("Content-Range", *out.ContentRange)
		if out.ContentLength != nil {
			rw.Header().Set("Content-Length", strconv.FormatInt(*out.ContentLength, 10))
		}
		rw.WriteHeader(http.StatusPartialContent)
	} else if byteRange != "" {
		if out.ContentLength != nil {
			rw.Header().Set("Content-Length", strconv.FormatInt(*out.ContentLength, 10))
		}
		rw.WriteHeader(http.StatusPartialContent)
	} else {
		if out.ContentLength != nil {
			rw.Header().Set("Content-Length", strconv.FormatInt(*out.ContentLength, 10))
		}
		rw.WriteHeader(http.StatusOK)
	}

	_, _ = io.Copy(rw, out.Body)
}

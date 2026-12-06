package config

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
)

const (
	AppName        = "Explorateur S3"
	AppID          = "fr.explorateur-s3.app"
	PortableDirMac = "explorateur-s3-portable-data"
)

// Credentials correspond aux informations nécessaires pour se connecter à un service S3.
type Credentials struct {
	AccessKeyID     string `json:"aws_access_key_id"`
	SecretAccessKey string `json:"aws_secret_access_key"`
	EndpointURL     string `json:"endpoint_url"`
	RegionName      string `json:"region_name"`
}

// Profile représente un profil S3 enregistré.
type Profile struct {
	RawCfg     string `json:"raw_cfg"`
	VerifySSL  bool   `json:"verify_ssl"`
	LastBucket string `json:"last_bucket"`
}

// UIState conserve l'état visuel et les préférences de la fenêtre.
type UIState struct {
	Geometry   string `json:"geometry,omitempty"`
	Zoomed     bool   `json:"zoomed,omitempty"`
	Sidebar    bool   `json:"sidebar"`
	SidebarW   int    `json:"sidebar_w"`
	Inspector  bool   `json:"inspector"`
	InspectorW int    `json:"inspector_w"`
	Theme      string         `json:"theme"` // "light", "dark" ou "system"
	ColWidths  map[string]int `json:"col_widths,omitempty"`
}

// StoreData est la structure racine sérialisée dans profiles.json.
type StoreData struct {
	LastProfile *string            `json:"last_profile"`
	Profiles    map[string]Profile `json:"profiles"`
	UI          UIState            `json:"ui"`
}

// ProfileStore gère le chargement et la sauvegarde atomique de profiles.json.
type ProfileStore struct {
	path string
	mu   sync.RWMutex
	data StoreData
}

// AppDir renvoie le dossier contenant l'application.
func AppDir() string {
	exe, err := os.Executable()
	if err != nil {
		return "."
	}
	exeDir := filepath.Dir(exe)
	if runtime.GOOS == "darwin" && strings.HasSuffix(exeDir, ".app/Contents/MacOS") {
		return filepath.Dir(filepath.Dir(filepath.Dir(exeDir)))
	}
	return exeDir
}

// UserDataDir renvoie l'emplacement système standard pour les données utilisateur.
func UserDataDir() string {
	switch runtime.GOOS {
	case "darwin":
		home, err := os.UserHomeDir()
		if err != nil {
			return "."
		}
		return filepath.Join(home, "Library", "Application Support", AppID)
	case "windows":
		base := os.Getenv("LOCALAPPDATA")
		if base == "" {
			home, _ := os.UserHomeDir()
			base = filepath.Join(home, "AppData", "Local")
		}
		return filepath.Join(base, AppName)
	default:
		base := os.Getenv("XDG_CONFIG_HOME")
		if base == "" {
			home, _ := os.UserHomeDir()
			base = filepath.Join(home, ".config")
		}
		return filepath.Join(base, "explorateur-s3")
	}
}

// PortableDir vérifie si le dossier de données portable existe à côté de l'exécutable.
func PortableDir() string {
	name := "data"
	if runtime.GOOS == "darwin" {
		name = PortableDirMac
	}
	path := filepath.Join(AppDir(), name)
	if fi, err := os.Stat(path); err == nil && fi.IsDir() {
		return path
	}
	return ""
}

// ProfilesFilePath détermine le chemin exact du fichier profiles.json.
func ProfilesFilePath() string {
	if p := PortableDir(); p != "" {
		return filepath.Join(p, "profiles.json")
	}

	target := filepath.Join(UserDataDir(), "profiles.json")
	home, err := os.UserHomeDir()
	if err == nil {
		legacy := filepath.Join(home, ".s3_explorer_profiles.json")
		if _, err := os.Stat(target); os.IsNotExist(err) {
			if _, err := os.Stat(legacy); err == nil {
				_ = os.MkdirAll(filepath.Dir(target), 0755)
				_ = os.Rename(legacy, target)
			}
		}
	}
	return target
}

// NewProfileStore initialise le magasin de profils.
func NewProfileStore() (*ProfileStore, error) {
	path := ProfilesFilePath()
	store := &ProfileStore{
		path: path,
		data: StoreData{
			Profiles: make(map[string]Profile),
			UI: UIState{
				Sidebar:    true,
				SidebarW:   260,
				Inspector:  false,
				InspectorW: 300,
				Theme:      "system",
			},
		},
	}
	_ = store.load()
	return store, nil
}

func (s *ProfileStore) load() error {
	s.mu.Lock()
	defer s.mu.Unlock()

	f, err := os.Open(s.path)
	if err != nil {
		return err
	}
	defer f.Close()

	var data StoreData
	if err := json.NewDecoder(f).Decode(&data); err != nil {
		return err
	}
	if data.Profiles == nil {
		data.Profiles = make(map[string]Profile)
	}
	if data.UI.SidebarW <= 0 {
		data.UI.SidebarW = 260
	}
	if data.UI.InspectorW <= 0 {
		data.UI.InspectorW = 300
	}
	if data.UI.Theme == "" {
		data.UI.Theme = "system"
	}
	s.data = data
	return nil
}

// GetData renvoie une copie des données actuelles.
func (s *ProfileStore) GetData() StoreData {
	s.mu.RLock()
	defer s.mu.RUnlock()
	return s.data
}

// Save écrit de manière atomique le contenu sur le disque avec permissions 0600.
func (s *ProfileStore) Save() error {
	s.mu.RLock()
	data := s.data
	s.mu.RUnlock()

	dir := filepath.Dir(s.path)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return err
	}

	tmpFile := s.path + ".tmp"
	f, err := os.OpenFile(tmpFile, os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0600)
	if err != nil {
		return err
	}

	encoder := json.NewEncoder(f)
	encoder.SetIndent("", "  ")
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(data); err != nil {
		f.Close()
		_ = os.Remove(tmpFile)
		return err
	}
	if err := f.Close(); err != nil {
		_ = os.Remove(tmpFile)
		return err
	}

	if err := os.Rename(tmpFile, s.path); err != nil {
		_ = os.Remove(tmpFile)
		return err
	}

	if runtime.GOOS != "windows" {
		_ = os.Chmod(s.path, 0600)
	}
	return nil
}

// SetProfile ajoute ou met à jour un profil.
func (s *ProfileStore) SetProfile(name string, profile Profile) error {
	s.mu.Lock()
	s.data.Profiles[name] = profile
	s.mu.Unlock()
	return s.Save()
}

// DeleteProfile supprime un profil existant.
func (s *ProfileStore) DeleteProfile(name string) error {
	s.mu.Lock()
	delete(s.data.Profiles, name)
	if s.data.LastProfile != nil && *s.data.LastProfile == name {
		s.data.LastProfile = nil
		for k := range s.data.Profiles {
			copyK := k
			s.data.LastProfile = &copyK
			break
		}
	}
	s.mu.Unlock()
	return s.Save()
}

// SetLastProfile met à jour le dernier profil sélectionné.
func (s *ProfileStore) SetLastProfile(name string) error {
	s.mu.Lock()
	if name == "" {
		s.data.LastProfile = nil
	} else {
		s.data.LastProfile = &name
	}
	s.mu.Unlock()
	return s.Save()
}

// SetLastBucket enregistre le dernier bucket visité pour un profil.
func (s *ProfileStore) SetLastBucket(profileName, bucket string) error {
	s.mu.Lock()
	if p, ok := s.data.Profiles[profileName]; ok {
		p.LastBucket = bucket
		s.data.Profiles[profileName] = p
	}
	s.mu.Unlock()
	return s.Save()
}

// SetUI met à jour l'état de l'interface.
func (s *ProfileStore) SetUI(ui UIState) error {
	s.mu.Lock()
	s.data.UI = ui
	s.mu.Unlock()
	return s.Save()
}

// ParseS3CfgContent analyse le contenu d'un fichier .s3cfg.
func ParseS3CfgContent(content string) (Credentials, error) {
	reader := bufio.NewReader(strings.NewReader(content))
	props := make(map[string]string)

	for {
		line, err := reader.ReadString('\n')
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "#") || strings.HasPrefix(line, ";") || line == "" || strings.HasPrefix(line, "[") {
			if err != nil {
				break
			}
			continue
		}
		parts := strings.SplitN(line, "=", 2)
		if len(parts) == 2 {
			k := strings.ToLower(strings.TrimSpace(parts[0]))
			v := strings.TrimSpace(parts[1])
			props[k] = v
		}
		if err != nil {
			if errors.Is(err, io.EOF) {
				break
			}
			return Credentials{}, err
		}
	}

	accessKey := props["access_key"]
	secretKey := props["secret_key"]
	hostBase := props["host_base"]
	if hostBase == "" {
		hostBase = "s3.amazonaws.com"
	}
	useHTTPS := true
	if val, ok := props["use_https"]; ok {
		useHTTPS = strings.ToLower(val) == "true"
	}
	region := props["bucket_location"]

	if accessKey == "" || secretKey == "" {
		return Credentials{}, fmt.Errorf("access_key ou secret_key introuvable dans la configuration")
	}

	protocol := "https"
	if !useHTTPS {
		protocol = "http"
	}
	endpointURL := hostBase
	if !strings.HasPrefix(hostBase, "http://") && !strings.HasPrefix(hostBase, "https://") {
		endpointURL = fmt.Sprintf("%s://%s", protocol, hostBase)
	}

	return Credentials{
		AccessKeyID:     accessKey,
		SecretAccessKey: secretKey,
		EndpointURL:     endpointURL,
		RegionName:      region,
	}, nil
}

var httpRegex = regexp.MustCompile(`(?i)^https?://`)

// BuildS3Cfg reconstruit la chaîne de configuration .s3cfg.
func BuildS3Cfg(creds Credentials) string {
	url := strings.TrimSpace(creds.EndpointURL)
	if url == "" {
		url = "https://s3.amazonaws.com"
	}
	useHTTPS := !strings.HasPrefix(strings.ToLower(url), "http://")
	host := httpRegex.ReplaceAllString(url, "")
	host = strings.TrimRight(host, "/")

	region := strings.TrimSpace(creds.RegionName)

	useHTTPSStr := "False"
	if useHTTPS {
		useHTTPSStr = "True"
	}

	return fmt.Sprintf("[default]\naccess_key = %s\nsecret_key = %s\nhost_base = %s\nhost_bucket = %s\nuse_https = %s\nbucket_location = %s\n",
		creds.AccessKeyID,
		creds.SecretAccessKey,
		host,
		host,
		useHTTPSStr,
		region,
	)
}

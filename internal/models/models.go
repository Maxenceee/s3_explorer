package models

import (
	"path/filepath"
	"strings"
	"time"
)

// Item représente un fichier ou dossier dans la liste S3.
type Item struct {
	Name         string    `json:"name"`
	Key          string    `json:"key"`
	Type         string    `json:"type"` // "folder" ou "file"
	Size         int64     `json:"size"`
	LastModified time.Time `json:"last_modified,omitempty"`
	DateStr      string    `json:"date_str"`
	Icon         string    `json:"icon"`
	Ext          string    `json:"ext"`
}

// BucketInfo représente un bucket S3.
type BucketInfo struct {
	Name         string    `json:"name"`
	CreationDate time.Time `json:"creation_date,omitempty"`
	DateStr      string    `json:"date_str"`
}

// PreviewResult contient les données d'aperçu d'un élément S3.
type PreviewResult struct {
	Kind        string `json:"kind"` // "image", "text", "video", "audio", "pdf", "none"
	ContentType string `json:"content_type"`
	Size        int64  `json:"size"`
	Message     string `json:"message,omitempty"`
	Text        string `json:"text,omitempty"`
	Truncated   bool   `json:"truncated,omitempty"`
	DataURL     string `json:"data_url,omitempty"`
	URL         string `json:"url,omitempty"`
}

// FolderStats contient les statistiques de calcul récursif d'un dossier.
type FolderStats struct {
	TotalSize  int64 `json:"total_size"`
	FileCount  int   `json:"file_count"`
	InProgress bool  `json:"in_progress"`
}

// TaskInfo est la représentation d'une tâche de transfert ou d'opération S3.
type TaskInfo struct {
	ID         string  `json:"id"`
	Label      string  `json:"label"`
	Detail     string  `json:"detail"`
	Status     string  `json:"status"` // "running", "done", "error", "cancelled"
	Progress   float64 `json:"progress"` // 0.0 - 1.0 (-1 si indéterminé)
	BytesDone  int64   `json:"bytes_done"`
	BytesTotal int64   `json:"bytes_total"`
	Speed      int64   `json:"speed"` // octets/seconde
	ETA        int     `json:"eta"`   // secondes estimées restantes
}

// Extensions reconnues pour l'attribution d'icônes et l'aperçu.
var (
	ImageExt = map[string]bool{
		".png": true, ".jpg": true, ".jpeg": true, ".gif": true,
		".webp": true, ".bmp": true, ".ico": true, ".tiff": true, ".tif": true,
	}

	CodeExt = map[string]bool{
		".py": true, ".go": true, ".js": true, ".ts": true, ".jsx": true, ".tsx": true,
		".html": true, ".css": true, ".scss": true, ".json": true, ".yaml": true,
		".yml": true, ".toml": true, ".xml": true, ".sh": true, ".bash": true,
		".zsh": true, ".sql": true, ".rs": true, ".c": true, ".cpp": true, ".h": true,
		".java": true, ".kt": true, ".php": true, ".rb": true, ".swift": true,
	}

	ArchiveExt = map[string]bool{
		".zip": true, ".tar": true, ".gz": true, ".tgz": true,
		".bz2": true, ".7z": true, ".rar": true, ".xz": true,
	}

	VideoExt = map[string]bool{
		".mp4": true, ".mov": true, ".webm": true, ".m4v": true,
		".ogv": true, ".mkv": true, ".avi": true,
	}

	AudioExt = map[string]bool{
		".mp3": true, ".wav": true, ".ogg": true, ".flac": true,
		".m4a": true, ".aac": true,
	}

	MediaExt = map[string]bool{
		".mp3": true, ".wav": true, ".ogg": true, ".flac": true, ".m4a": true, ".aac": true,
		".mp4": true, ".mov": true, ".avi": true, ".mkv": true, ".webm": true, ".m4v": true, ".ogv": true,
	}

	DataExt = map[string]bool{
		".csv": true, ".tsv": true, ".parquet": true, ".avro": true,
		".feather": true, ".orc": true, ".sqlite": true, ".db": true,
	}

	DocExt = map[string]bool{
		".pdf": true,
	}

	TextExt = map[string]bool{
		".txt": true, ".md": true, ".log": true, ".ini": true, ".cfg": true,
		".conf": true, ".env": true, ".s3cfg": true,
	}
)

// DetermineIcon détermine le nom de l'icône selon l'extension.
func DetermineIcon(name string, isFolder bool) (string, string) {
	if isFolder {
		return "folder", ""
	}
	ext := strings.ToLower(filepath.Ext(name))
	switch {
	case DocExt[ext]:
		return "file_pdf", ext
	case ImageExt[ext]:
		return "file_image", ext
	case CodeExt[ext]:
		return "file_code", ext
	case TextExt[ext]:
		return "file_text", ext
	case ArchiveExt[ext]:
		return "file_archive", ext
	case DataExt[ext]:
		return "file_data", ext
	case MediaExt[ext]:
		return "file_media", ext
	default:
		return "file_generic", ext
	}
}

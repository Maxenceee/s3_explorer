package preview

import (
	"bytes"
	"context"
	"encoding/base64"
	"fmt"
	"image"
	"image/png"
	"net/url"
	"path/filepath"
	"strings"
	"time"
	"unicode/utf8"

	_ "golang.org/x/image/bmp"
	_ "golang.org/x/image/webp"

	"s3-explorer/internal/models"
	"s3-explorer/internal/s3client"
)

const (
	PreviewImageMax  = 20 * 1024 * 1024 // 20 Mo
	PreviewTextBytes = 128 * 1024       // 128 Ko
)

// DetectMimeType renvoie le type MIME standard selon l'extension de fichier.
func DetectMimeType(filename string) string {
	ext := strings.ToLower(filepath.Ext(filename))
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
	case ".gif":
		return "image/gif"
	case ".png":
		return "image/png"
	case ".jpg", ".jpeg":
		return "image/jpeg"
	case ".webp":
		return "image/webp"
	case ".svg":
		return "image/svg+xml"
	case ".ico":
		return "image/x-icon"
	case ".bmp":
		return "image/bmp"
	default:
		return ""
	}
}

// FetchPreview extrait l'aperçu d'un élément S3.
func FetchPreview(ctx context.Context, client *s3client.Client, bucket string, item models.Item) models.PreviewResult {
	ext := strings.ToLower(filepath.Ext(item.Name))
	size := item.Size

	detectedMime := DetectMimeType(item.Name)
	fallbackURL := fmt.Sprintf("/api/preview?bucket=%s&key=%s", url.QueryEscape(bucket), url.QueryEscape(item.Key))

	// Génération d'une URL présignée instantanée (0ms, signature HMAC locale) avec Content-Type et Content-Disposition inline.
	// Cette URL permet à WebKit / AVPlayer de streamer directement avec accélération matérielle,
	// recherche fluide (Range requests) et sans latence IPC.
	previewURL, err := client.GeneratePresignedPreviewURL(ctx, bucket, item.Key, detectedMime, 24*time.Hour)
	if err != nil || previewURL == "" {
		previewURL = fallbackURL
	}

	result := models.PreviewResult{
		Kind:        "none",
		ContentType: detectedMime,
		Size:        size,
		URL:         previewURL,
	}

	// 1. PDF
	if ext == ".pdf" {
		result.Kind = "pdf"
		result.ContentType = "application/pdf"
		return result
	}

	// 2. Vidéo
	if models.VideoExt[ext] {
		result.Kind = "video"
		if result.ContentType == "" {
			result.ContentType = "video/mp4"
		}
		return result
	}

	// 3. Audio
	if models.AudioExt[ext] {
		result.Kind = "audio"
		if result.ContentType == "" {
			result.ContentType = "audio/mpeg"
		}
		return result
	}

	// 4. Image Web standard (GIF animé, PNG, JPEG, WebP, SVG, BMP, ICO)
	// Ne PAS décoder/ré-encoder sur le CPU Go : le navigateur WebKit/Blink
	// sait les afficher à pleine vitesse matérielle, en conservant l'animation complète des GIFs
	// et la transparence alpha des PNG/WebP/GIF.
	if ext == ".gif" || ext == ".png" || ext == ".jpg" || ext == ".jpeg" || ext == ".webp" || ext == ".svg" || ext == ".ico" || ext == ".bmp" {
		result.Kind = "image"
		return result
	}

	// Autres formats d'images exotiques (TIFF, etc.)
	if models.ImageExt[ext] {
		if size > PreviewImageMax {
			result.Message = "Image trop lourde pour l’aperçu (> 20 Mo)"
			return result
		}
		data, _, _, err := client.GetObjectBytes(ctx, bucket, item.Key, 0)
		if err != nil {
			result.Message = fmt.Sprintf("Aperçu indisponible : %s", s3client.FriendlyError(err))
			return result
		}

		img, _, err := image.Decode(bytes.NewReader(data))
		if err == nil {
			var buf bytes.Buffer
			if err := png.Encode(&buf, img); err == nil {
				result.Kind = "image"
				result.DataURL = fmt.Sprintf("data:image/png;base64,%s", base64.StdEncoding.EncodeToString(buf.Bytes()))
				return result
			}
		}
		result.Kind = "image"
		return result
	}

	// 5. Fichier vide
	if size == 0 {
		result.Message = "Fichier vide"
		return result
	}

	// 6. Fichier binaire / archive sans preview texte
	if models.ArchiveExt[ext] || models.DataExt[ext] {
		result.Message = "Pas d’aperçu disponible pour ce type de fichier"
		return result
	}

	// 7. Texte / Code
	data, _, _, err := client.GetObjectBytes(ctx, bucket, item.Key, PreviewTextBytes)
	if err != nil {
		result.Message = fmt.Sprintf("Aperçu indisponible : %s", s3client.FriendlyError(err))
		return result
	}

	// Détection binaire : octets nuls dans les premiers 4 Ko
	checkLen := len(data)
	if checkLen > 4096 {
		checkLen = 4096
	}
	if bytes.IndexByte(data[:checkLen], 0x00) != -1 {
		result.Message = "Fichier binaire : pas d’aperçu texte"
		return result
	}

	// Décodage texte
	result.Kind = "text"
	result.Text = cleanString(data)
	result.Truncated = size > int64(len(data))
	return result
}

func cleanString(data []byte) string {
	if utf8.Valid(data) {
		return string(data)
	}
	var b strings.Builder
	b.Grow(len(data))
	for len(data) > 0 {
		r, size := utf8.DecodeRune(data)
		b.WriteRune(r)
		data = data[size:]
	}
	return b.String()
}

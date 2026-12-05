package preview

import (
	"bytes"
	"context"
	"encoding/base64"
	"fmt"
	"image"
	_ "image/gif"
	"image/jpeg"
	_ "image/png"
	"net/url"
	"path/filepath"
	"strings"
	"unicode/utf8"

	_ "golang.org/x/image/bmp"
	"golang.org/x/image/draw"
	_ "golang.org/x/image/webp"

	"s3-explorer/internal/models"
	"s3-explorer/internal/s3client"
)

const (
	PreviewImageMax  = 20 * 1024 * 1024 // 20 Mo
	PreviewTextBytes = 128 * 1024       // 128 Ko
)

// FetchPreview extrait l'aperçu d'un élément S3.
func FetchPreview(ctx context.Context, client *s3client.Client, bucket string, item models.Item) models.PreviewResult {
	ext := strings.ToLower(filepath.Ext(item.Name))
	head, err := client.HeadObject(ctx, bucket, item.Key)
	ctype := "—"
	size := item.Size
	if err == nil && head != nil {
		if head.ContentType != nil {
			ctype = *head.ContentType
		}
		if head.ContentLength != nil {
			size = *head.ContentLength
		}
	}

	result := models.PreviewResult{
		Kind:        "none",
		ContentType: ctype,
		Size:        size,
	}

	previewURL := fmt.Sprintf("/api/preview?bucket=%s&key=%s", url.QueryEscape(bucket), url.QueryEscape(item.Key))

	// 1. PDF
	if ext == ".pdf" || strings.Contains(strings.ToLower(ctype), "pdf") {
		result.Kind = "pdf"
		result.ContentType = "application/pdf"
		result.URL = previewURL
		return result
	}

	// 2. Vidéo
	if models.VideoExt[ext] || strings.HasPrefix(ctype, "video/") {
		result.Kind = "video"
		if ctype == "—" || strings.Contains(ctype, "octet-stream") {
			switch ext {
			case ".mp4", ".m4v":
				result.ContentType = "video/mp4"
			case ".webm":
				result.ContentType = "video/webm"
			case ".mov":
				result.ContentType = "video/quicktime"
			case ".ogv":
				result.ContentType = "video/ogg"
			default:
				result.ContentType = "video/mp4"
			}
		} else {
			result.ContentType = ctype
		}
		result.URL = previewURL
		return result
	}

	// 3. Audio
	if models.AudioExt[ext] || strings.HasPrefix(ctype, "audio/") {
		result.Kind = "audio"
		if ctype == "—" || strings.Contains(ctype, "octet-stream") {
			switch ext {
			case ".mp3":
				result.ContentType = "audio/mpeg"
			case ".wav":
				result.ContentType = "audio/wav"
			case ".ogg":
				result.ContentType = "audio/ogg"
			case ".flac":
				result.ContentType = "audio/flac"
			case ".m4a":
				result.ContentType = "audio/mp4"
			case ".aac":
				result.ContentType = "audio/aac"
			default:
				result.ContentType = "audio/mpeg"
			}
		} else {
			result.ContentType = ctype
		}
		result.URL = previewURL
		return result
	}

	// 4. Image
	if models.ImageExt[ext] || strings.HasPrefix(ctype, "image/") {
		result.URL = previewURL
		if size > PreviewImageMax {
			result.Message = "Image trop lourde pour l’aperçu (> 20 Mo)"
			return result
		}
		data, _, _, err := client.GetObjectBytes(ctx, bucket, item.Key, 0)
		if err != nil {
			result.Message = fmt.Sprintf("Aperçu indisponible : %s", s3client.FriendlyError(err))
			return result
		}

		img, format, err := image.Decode(bytes.NewReader(data))
		if err != nil {
			result.Message = "Format d'image non pris en charge ou corrompu"
			return result
		}

		// Redimensionnement max 1600x1600 pour la fluidité d'affichage
		bounds := img.Bounds()
		w, h := bounds.Dx(), bounds.Dy()
		maxDim := 1600
		if w > maxDim || h > maxDim {
			var newW, newH int
			if w > h {
				newW = maxDim
				newH = (h * maxDim) / w
			} else {
				newH = maxDim
				newW = (w * maxDim) / h
			}
			dst := image.NewRGBA(image.Rect(0, 0, newW, newH))
			draw.BiLinear.Scale(dst, dst.Bounds(), img, bounds, draw.Over, nil)
			img = dst
		}

		var buf bytes.Buffer
		mimeType := "image/jpeg"
		if format == "png" {
			mimeType = "image/png"
			_ = jpeg.Encode(&buf, img, &jpeg.Options{Quality: 88})
		} else {
			_ = jpeg.Encode(&buf, img, &jpeg.Options{Quality: 88})
		}

		dataURL := fmt.Sprintf("data:%s;base64,%s", mimeType, base64.StdEncoding.EncodeToString(buf.Bytes()))
		result.Kind = "image"
		result.DataURL = dataURL
		return result
	}

	// 5. Fichier binaire / archive sans preview texte
	if models.ArchiveExt[ext] || models.DataExt[ext] {
		result.Message = "Pas d’aperçu disponible pour ce type de fichier"
		return result
	}

	// 6. Fichier vide
	if size == 0 {
		result.Message = "Fichier vide"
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

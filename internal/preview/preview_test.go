package preview

import (
	"testing"
)

func TestDetectMimeType(t *testing.T) {
	cases := map[string]string{
		"anim.gif":          "image/gif",
		"photo.jpg":         "image/jpeg",
		"photo.jpeg":        "image/jpeg",
		"icon.png":          "image/png",
		"graphic.webp":      "image/webp",
		"vector.svg":        "image/svg+xml",
		"video.mp4":         "video/mp4" ,
		"clip.mov":          "video/quicktime",
		"stream.webm":       "video/webm",
		"audio.mp3":         "audio/mpeg",
		"sample.wav":        "audio/wav",
		"document.pdf":      "application/pdf",
		"notes.txt":         "",
		"unknown.xyz":       "",
	}

	for filename, expected := range cases {
		got := DetectMimeType(filename)
		if got != expected {
			t.Errorf("DetectMimeType(%q) = %q; expected %q", filename, got, expected)
		}
	}
}

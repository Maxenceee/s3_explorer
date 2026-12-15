package s3client

import (
	"context"
	"io"
	"mime"
	"os"
	"path/filepath"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

// ProgressWriter suit l'avancement de la lecture/écriture.
type ProgressWriter struct {
	writer     io.Writer
	onProgress func(bytesWritten int64)
}

func (pw *ProgressWriter) Write(p []byte) (int, error) {
	n, err := pw.writer.Write(p)
	if n > 0 && pw.onProgress != nil {
		pw.onProgress(int64(n))
	}
	return n, err
}

// ProgressReader suit l'avancement de la lecture lors de l'upload.
type ProgressReader struct {
	reader     io.Reader
	onProgress func(bytesRead int64)
}

func (pr *ProgressReader) Read(p []byte) (int, error) {
	n, err := pr.reader.Read(p)
	if n > 0 && pr.onProgress != nil {
		pr.onProgress(int64(n))
	}
	return n, err
}

func (pr *ProgressReader) Seek(offset int64, whence int) (int64, error) {
	if seeker, ok := pr.reader.(io.Seeker); ok {
		return seeker.Seek(offset, whence)
	}
	return 0, nil
}

// DownloadFile télécharge un objet S3 vers un fichier local avec suivi de progression.
func (c *Client) DownloadFile(ctx context.Context, bucket, key, destPath string, onBytes func(n int64)) error {
	if err := os.MkdirAll(filepath.Dir(destPath), 0755); err != nil {
		return err
	}

	out, err := c.s3Client.GetObject(ctx, &s3.GetObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	})
	if err != nil {
		return err
	}
	defer out.Body.Close()

	destFile, err := os.Create(destPath)
	if err != nil {
		return err
	}
	defer destFile.Close()

	pw := &ProgressWriter{
		writer:     destFile,
		onProgress: onBytes,
	}

	_, err = io.Copy(pw, out.Body)
	return err
}

// UploadFile envoie un fichier local vers S3 avec suivi de progression.
func (c *Client) UploadFile(ctx context.Context, bucket, key, srcPath string, onBytes func(n int64)) error {
	file, err := os.Open(srcPath)
	if err != nil {
		return err
	}
	defer file.Close()

	fi, err := file.Stat()
	if err != nil {
		return err
	}

	contentType := mime.TypeByExtension(filepath.Ext(srcPath))
	if contentType == "" {
		contentType = "application/octet-stream"
	}

	pr := &ProgressReader{
		reader:     file,
		onProgress: onBytes,
	}

	input := &s3.PutObjectInput{
		Bucket:        aws.String(bucket),
		Key:           aws.String(key),
		Body:          pr,
		ContentLength: aws.Int64(fi.Size()),
		ContentType:   aws.String(contentType),
	}

	_, err = c.s3Client.PutObject(ctx, input)
	return err
}

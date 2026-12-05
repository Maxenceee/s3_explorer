package s3client

import (
	"context"
	"crypto/md5"
	"crypto/tls"
	"encoding/base64"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"

	"github.com/aws/aws-sdk-go-v2/aws"
	awsmiddleware "github.com/aws/aws-sdk-go-v2/aws/middleware"
	v4 "github.com/aws/aws-sdk-go-v2/aws/signer/v4"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	s3types "github.com/aws/aws-sdk-go-v2/service/s3/types"
	"github.com/aws/smithy-go/middleware"
	smithyhttp "github.com/aws/smithy-go/transport/http"

	"s3-explorer/internal/config"
	"s3-explorer/internal/models"
)

// Client encapsule le client S3 avec toutes les spécificités de compatibilité.
type Client struct {
	s3Client      *s3.Client
	presignClient *s3.PresignClient
	creds         config.Credentials
	verifySSL     bool
}

// NewClient instancie un client S3 configuré pour Ceph, MinIO, ECS, GCS et AWS.
func NewClient(creds config.Credentials, verifySSL bool) (*Client, error) {
	tr := &http.Transport{
		Proxy: http.ProxyFromEnvironment,
		TLSClientConfig: &tls.Config{
			InsecureSkipVerify: !verifySSL,
		},
		MaxIdleConns:        32,
		MaxIdleConnsPerHost: 32,
		IdleConnTimeout:     60 * time.Second,
	}
	httpClient := &http.Client{
		Transport: tr,
		Timeout:   0, // géré via contextes individuels
	}

	endpoint := creds.EndpointURL
	region := creds.RegionName
	if region == "" {
		region = "us-east-1"
	}

	cfg := aws.Config{
		Region: region,
		Credentials: credentials.NewStaticCredentialsProvider(
			creds.AccessKeyID,
			creds.SecretAccessKey,
			"",
		),
		HTTPClient:                 httpClient,
		RetryMaxAttempts:           3,
		RequestChecksumCalculation: aws.RequestChecksumCalculationWhenRequired,
		ResponseChecksumValidation: aws.ResponseChecksumValidationWhenRequired,
	}

	s3Client := s3.NewFromConfig(cfg, func(o *s3.Options) {
		if endpoint != "" {
			o.BaseEndpoint = aws.String(endpoint)
		}
		o.UsePathStyle = true
		// On s'assure d'injecter le header Content-MD5 requis par Dell EMC ECS sur DeleteObjects
		o.APIOptions = append(o.APIOptions, addContentMD5Middleware)
		// Suppression de x-id qui provoque des erreurs 400 Invalid argument sur GCS et appliances S3
		o.APIOptions = append(o.APIOptions, func(stack *middleware.Stack) error {
			return stack.Build.Add(removeXIdMiddleware{}, middleware.After)
		})
		// Exclusion des headers modifiés ou non supportés par GCS / proxies intermédiaires (comme Accept-Encoding: gzip(gfe))
		ignoreSigningHeaders(o, []string{
			"Accept-Encoding",
			"Amz-Sdk-Invocation-Id",
			"Amz-Sdk-Request",
		})
	})

	presignClient := s3.NewPresignClient(s3Client)

	return &Client{
		s3Client:      s3Client,
		presignClient: presignClient,
		creds:         creds,
		verifySSL:     verifySSL,
	}, nil
}

type ignoredHeadersKey struct{}

func ignoreSigningHeaders(o *s3.Options, headers []string) {
	o.APIOptions = append(o.APIOptions, func(stack *middleware.Stack) error {
		_ = stack.Finalize.Insert(ignoreHeaders(headers), "Signing", middleware.Before)
		_ = stack.Finalize.Insert(restoreIgnored(headers), "Signing", middleware.After)
		return nil
	})
}

func ignoreHeaders(headers []string) middleware.FinalizeMiddleware {
	return middleware.FinalizeMiddlewareFunc(
		"IgnoreHeaders",
		func(ctx context.Context, in middleware.FinalizeInput, next middleware.FinalizeHandler) (out middleware.FinalizeOutput, metadata middleware.Metadata, err error) {
			req, ok := in.Request.(*smithyhttp.Request)
			if !ok {
				return out, metadata, &v4.SigningError{Err: fmt.Errorf("unexpected request type %T", in.Request)}
			}
			ignored := make(map[string]string, len(headers))
			for _, h := range headers {
				ignored[h] = req.Header.Get(h)
				req.Header.Del(h)
			}
			ctx = middleware.WithStackValue(ctx, ignoredHeadersKey{}, ignored)
			return next.HandleFinalize(ctx, in)
		},
	)
}

func restoreIgnored(headers []string) middleware.FinalizeMiddleware {
	return middleware.FinalizeMiddlewareFunc(
		"RestoreIgnored",
		func(ctx context.Context, in middleware.FinalizeInput, next middleware.FinalizeHandler) (out middleware.FinalizeOutput, metadata middleware.Metadata, err error) {
			req, ok := in.Request.(*smithyhttp.Request)
			if !ok {
				return out, metadata, &v4.SigningError{Err: fmt.Errorf("unexpected request type %T", in.Request)}
			}
			ignored, _ := middleware.GetStackValue(ctx, ignoredHeadersKey{}).(map[string]string)
			for k, v := range ignored {
				if v != "" {
					req.Header.Set(k, v)
				}
			}
			return next.HandleFinalize(ctx, in)
		},
	)
}

type removeXIdMiddleware struct{}

func (removeXIdMiddleware) ID() string {
	return "RemoveXIdQueryParameter"
}

func (removeXIdMiddleware) HandleBuild(
	ctx context.Context,
	in middleware.BuildInput,
	next middleware.BuildHandler,
) (middleware.BuildOutput, middleware.Metadata, error) {
	if req, ok := in.Request.(*smithyhttp.Request); ok && req != nil && req.URL != nil {
		queryVals := req.URL.Query()
		if _, exists := queryVals["x-id"]; exists {
			queryVals.Del("x-id")
			req.URL.RawQuery = queryVals.Encode()
		}
	}
	return next.HandleBuild(ctx, in)
}

// addContentMD5Middleware injecte Content-MD5 sur DeleteObjects si absent.
func addContentMD5Middleware(stack *middleware.Stack) error {
	return stack.Build.Add(middleware.BuildMiddlewareFunc("InjectContentMD5", func(ctx context.Context, in middleware.BuildInput, next middleware.BuildHandler) (middleware.BuildOutput, middleware.Metadata, error) {
		op := awsmiddleware.GetOperationName(ctx)
		if op == "DeleteObjects" {
			if req, ok := in.Request.(*smithyhttp.Request); ok && req != nil && req.Header.Get("Content-MD5") == "" {
				if seeker, ok := req.Body.(io.ReadSeeker); ok && seeker != nil {
					hasher := md5.New()
					_, _ = seeker.Seek(0, io.SeekStart)
					_, _ = io.Copy(hasher, seeker)
					_, _ = seeker.Seek(0, io.SeekStart)
					md5Sum := base64.StdEncoding.EncodeToString(hasher.Sum(nil))
					req.Header.Set("Content-MD5", md5Sum)
				}
			}
		}
		return next.HandleBuild(ctx, in)
	}), middleware.Before)
}

// ListBuckets récupère la liste des buckets triés par nom.
func (c *Client) ListBuckets(ctx context.Context) ([]models.BucketInfo, error) {
	out, err := c.s3Client.ListBuckets(ctx, &s3.ListBucketsInput{})
	if err != nil {
		return nil, err
	}

	buckets := make([]models.BucketInfo, 0, len(out.Buckets))
	for _, b := range out.Buckets {
		name := aws.ToString(b.Name)
		var t time.Time
		dateStr := "—"
		if b.CreationDate != nil {
			t = *b.CreationDate
			dateStr = t.Local().Format("02/01/2006 15:04")
		}
		buckets = append(buckets, models.BucketInfo{
			Name:         name,
			CreationDate: t,
			DateStr:      dateStr,
		})
	}

	sort.Slice(buckets, func(i, j int) bool {
		return naturalLess(buckets[i].Name, buckets[j].Name)
	})

	return buckets, nil
}

// CreateBucket crée un nouveau bucket.
func (c *Client) CreateBucket(ctx context.Context, bucketName string) error {
	_, err := c.s3Client.CreateBucket(ctx, &s3.CreateBucketInput{
		Bucket: aws.String(bucketName),
	})
	return err
}

// DeleteBucket supprime un bucket vide.
func (c *Client) DeleteBucket(ctx context.Context, bucketName string) error {
	_, err := c.s3Client.DeleteBucket(ctx, &s3.DeleteBucketInput{
		Bucket: aws.String(bucketName),
	})
	return err
}

// ListObjects liste les éléments (dossiers et fichiers) à un niveau d'arborescence donné.
func (c *Client) ListObjects(ctx context.Context, bucket, prefix string) ([]models.Item, error) {
	delimiter := "/"
	items := make([]models.Item, 0)
	paginator := s3.NewListObjectsV2Paginator(c.s3Client, &s3.ListObjectsV2Input{
		Bucket:    aws.String(bucket),
		Prefix:    aws.String(prefix),
		Delimiter: aws.String(delimiter),
	})

	for paginator.HasMorePages() {
		page, err := paginator.NextPage(ctx)
		if err != nil {
			return nil, err
		}

		// Dossiers virtuels (CommonPrefixes)
		for _, cp := range page.CommonPrefixes {
			cpPrefix := aws.ToString(cp.Prefix)
			clean := strings.TrimSuffix(cpPrefix, "/")
			parts := strings.Split(clean, "/")
			name := parts[len(parts)-1]
			icon, _ := models.DetermineIcon(name, true)

			items = append(items, models.Item{
				Name:    name,
				Key:     cpPrefix,
				Type:    "folder",
				Size:    0,
				DateStr: "—",
				Icon:    icon,
			})
		}

		// Fichiers (Contents)
		for _, obj := range page.Contents {
			key := aws.ToString(obj.Key)
			if key == prefix || strings.HasSuffix(key, "/") && obj.Size != nil && *obj.Size == 0 {
				continue
			}
			clean := strings.TrimPrefix(key, prefix)
			if strings.Contains(clean, "/") {
				continue
			}
			name := clean
			var t time.Time
			dateStr := "—"
			if obj.LastModified != nil {
				t = *obj.LastModified
				dateStr = t.Local().Format("02/01/2006 15:04")
			}
			size := aws.ToInt64(obj.Size)
			icon, ext := models.DetermineIcon(name, false)

			items = append(items, models.Item{
				Name:         name,
				Key:          key,
				Type:         "file",
				Size:         size,
				LastModified: t,
				DateStr:      dateStr,
				Icon:         icon,
				Ext:          ext,
			})
		}
	}

	sort.Slice(items, func(i, j int) bool {
		if items[i].Type != items[j].Type {
			return items[i].Type == "folder"
		}
		return naturalLess(items[i].Name, items[j].Name)
	})

	return items, nil
}

// HeadObject récupère les métadonnées de l'objet.
func (c *Client) HeadObject(ctx context.Context, bucket, key string) (*s3.HeadObjectOutput, error) {
	return c.s3Client.HeadObject(ctx, &s3.HeadObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	})
}

// GetObjectBytes lit jusqu'à maxBytes d'un objet.
func (c *Client) GetObjectBytes(ctx context.Context, bucket, key string, maxBytes int64) ([]byte, string, int64, error) {
	input := &s3.GetObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	}
	if maxBytes > 0 {
		input.Range = aws.String(fmt.Sprintf("bytes=0-%d", maxBytes-1))
	}
	out, err := c.s3Client.GetObject(ctx, input)
	if err != nil {
		return nil, "", 0, err
	}
	defer out.Body.Close()

	data, err := io.ReadAll(out.Body)
	if err != nil {
		return nil, "", 0, err
	}
	contentType := aws.ToString(out.ContentType)
	contentLength := aws.ToInt64(out.ContentLength)
	return data, contentType, contentLength, nil
}

// GetObjectStream ouvre un flux de lecture direct vers un objet S3,
// avec prise en charge optionnelle de la plage d'octets (HTTP Range, ex: "bytes=0-1024").
// L'appelant est responsable de fermer out.Body.
func (c *Client) GetObjectStream(ctx context.Context, bucket, key, byteRange string) (*s3.GetObjectOutput, error) {
	input := &s3.GetObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	}
	if byteRange != "" {
		input.Range = aws.String(byteRange)
	}
	return c.s3Client.GetObject(ctx, input)
}

// PutObject écrit un objet dans S3.
func (c *Client) PutObject(ctx context.Context, bucket, key string, body io.Reader, size int64, contentType string) error {
	input := &s3.PutObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
		Body:   body,
	}
	if size >= 0 {
		input.ContentLength = aws.Int64(size)
	}
	if contentType != "" {
		input.ContentType = aws.String(contentType)
	}
	_, err := c.s3Client.PutObject(ctx, input)
	return err
}

// CopyObject copie un objet au sein d'un même bucket ou entre buckets.
func (c *Client) CopyObject(ctx context.Context, srcBucket, srcKey, dstBucket, dstKey string) error {
	copySource := fmt.Sprintf("%s/%s", srcBucket, url.PathEscape(strings.TrimPrefix(srcKey, "/")))
	_, err := c.s3Client.CopyObject(ctx, &s3.CopyObjectInput{
		Bucket:     aws.String(dstBucket),
		Key:        aws.String(dstKey),
		CopySource: aws.String(copySource),
	})
	return err
}

// DeleteObject supprime un objet unitaire.
func (c *Client) DeleteObject(ctx context.Context, bucket, key string) error {
	_, err := c.s3Client.DeleteObject(ctx, &s3.DeleteObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	})
	return err
}

// DeleteObjects supprime par lots jusqu'à 1000 objets, avec fallback unitaire si besoin.
func (c *Client) DeleteObjects(ctx context.Context, bucket string, keys []string, onProgress func(done, total int)) error {
	total := len(keys)
	if total == 0 {
		return nil
	}

	done := 0
	batchSize := 1000

	for i := 0; i < total; i += batchSize {
		end := i + batchSize
		if end > total {
			end = total
		}
		batch := keys[i:end]

		objects := make([]s3types.ObjectIdentifier, len(batch))
		for idx, k := range batch {
			objects[idx] = s3types.ObjectIdentifier{Key: aws.String(k)}
		}

		resp, err := c.s3Client.DeleteObjects(ctx, &s3.DeleteObjectsInput{
			Bucket: aws.String(bucket),
			Delete: &s3types.Delete{
				Objects: objects,
				Quiet:   aws.Bool(true),
			},
		})

		// Si l'opération de lot a échoué complètement ou a retourné des erreurs, on tente le fallback unitaire
		if err != nil || (resp != nil && len(resp.Errors) > 0) {
			for _, k := range batch {
				_ = c.DeleteObject(ctx, bucket, k)
				done++
				if onProgress != nil {
					onProgress(done, total)
				}
			}
		} else {
			done += len(batch)
			if onProgress != nil {
				onProgress(done, total)
			}
		}
	}
	return nil
}

// GeneratePresignedURL crée une URL présignée GET valable jusqu'à 7 jours (604800s).
func (c *Client) GeneratePresignedURL(ctx context.Context, bucket, key string, expiry time.Duration) (string, error) {
	if expiry > 7*24*time.Hour {
		expiry = 7 * 24 * time.Hour
	}
	req, err := c.presignClient.PresignGetObject(ctx, &s3.GetObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	}, s3.WithPresignExpires(expiry))
	if err != nil {
		return "", err
	}
	return req.URL, nil
}

// GeneratePresignedPreviewURL crée une URL présignée GET avec override Content-Type et Content-Disposition pour l'aperçu inline rapide.
func (c *Client) GeneratePresignedPreviewURL(ctx context.Context, bucket, key, contentType string, expiry time.Duration) (string, error) {
	if expiry > 7*24*time.Hour {
		expiry = 7 * 24 * time.Hour
	}
	input := &s3.GetObjectInput{
		Bucket: aws.String(bucket),
		Key:    aws.String(key),
	}
	if contentType != "" {
		input.ResponseContentType = aws.String(contentType)
	}
	filename := filepath.Base(key)
	input.ResponseContentDisposition = aws.String(fmt.Sprintf("inline; filename=%q", filename))

	req, err := c.presignClient.PresignGetObject(ctx, input, s3.WithPresignExpires(expiry))
	if err != nil {
		return "", err
	}
	return req.URL, nil
}

// CalculateFolderSize calcule la taille totale et le nombre de fichiers sous un préfixe de dossier.
func (c *Client) CalculateFolderSize(ctx context.Context, bucket, prefix string) (int64, int, error) {
	paginator := s3.NewListObjectsV2Paginator(c.s3Client, &s3.ListObjectsV2Input{
		Bucket: aws.String(bucket),
		Prefix: aws.String(prefix),
	})

	var totalSize int64
	var count int

	for paginator.HasMorePages() {
		select {
		case <-ctx.Done():
			return totalSize, count, ctx.Err()
		default:
		}

		page, err := paginator.NextPage(ctx)
		if err != nil {
			return totalSize, count, err
		}

		for _, obj := range page.Contents {
			totalSize += aws.ToInt64(obj.Size)
			count++
		}
	}

	return totalSize, count, nil
}

// ListAllKeysInPrefix renvoie récursivement toutes les clés sous un préfixe donné (pour suppression ou download).
func (c *Client) ListAllKeysInPrefix(ctx context.Context, bucket, prefix string) ([]string, error) {
	var keys []string
	paginator := s3.NewListObjectsV2Paginator(c.s3Client, &s3.ListObjectsV2Input{
		Bucket: aws.String(bucket),
		Prefix: aws.String(prefix),
	})

	for paginator.HasMorePages() {
		page, err := paginator.NextPage(ctx)
		if err != nil {
			return nil, err
		}
		for _, obj := range page.Contents {
			keys = append(keys, aws.ToString(obj.Key))
		}
	}
	return keys, nil
}

// FriendlyError convertit une erreur S3/SDK en message lisible en français.
func FriendlyError(err error) string {
	if err == nil {
		return ""
	}
	msg := err.Error()

	// Erreurs S3 standards
	switch {
	case strings.Contains(msg, "SignatureDoesNotMatch"):
		return "Clé secrète incorrecte ou erreur de signature S3."
	case strings.Contains(msg, "AccessDenied") || strings.Contains(msg, "403"):
		return "Accès refusé. Vérifiez vos identifiants et les permissions du compte."
	case strings.Contains(msg, "InvalidArgument"):
		return "Paramètre de requête invalide pour ce serveur S3."
	case strings.Contains(msg, "NoSuchKey") || strings.Contains(msg, "404"):
		return "Fichier introuvable (déjà supprimé ?)."
	case strings.Contains(msg, "NoSuchBucket"):
		return "Ce bucket n’existe pas ou plus."
	case strings.Contains(msg, "InvalidAccessKeyId"):
		return "Clé d’accès inconnue du serveur."
	case strings.Contains(msg, "RequestTimeTooSkewed"):
		return "L’horloge de cet ordinateur est décalée par rapport au serveur."
	case strings.Contains(msg, "SlowDown"):
		return "Le serveur limite les requêtes, réessayez dans un instant."
	case strings.Contains(msg, "BucketNotEmpty"):
		return "Le bucket n’est pas vide."
	case strings.Contains(msg, "connection refused"):
		return "Connexion refusée : impossible de joindre le serveur."
	case strings.Contains(msg, "certificate") || strings.Contains(msg, "x509"):
		return "Erreur de certificat TLS. Désactivez la vérification SSL si le serveur utilise un certificat auto-signé."
	case strings.Contains(msg, "no such host"):
		return "Hôte introuvable : vérifiez l'adresse de l'endpoint."
	default:
		return msg
	}
}

// naturalLess implémente le tri naturel insensible à la casse.
func naturalLess(s1, s2 string) bool {
	r1, r2 := []rune(s1), []rune(s2)
	i, j := 0, 0
	for i < len(r1) && j < len(r2) {
		if unicode.IsDigit(r1[i]) && unicode.IsDigit(r2[j]) {
			// Extraire les nombres
			startI := i
			for i < len(r1) && unicode.IsDigit(r1[i]) {
				i++
			}
			num1, _ := strconv.ParseUint(string(r1[startI:i]), 10, 64)

			startJ := j
			for j < len(r2) && unicode.IsDigit(r2[j]) {
				j++
			}
			num2, _ := strconv.ParseUint(string(r2[startJ:j]), 10, 64)

			if num1 != num2 {
				return num1 < num2
			}
		} else {
			c1 := unicode.ToLower(r1[i])
			c2 := unicode.ToLower(r2[j])
			if c1 != c2 {
				return c1 < c2
			}
			i++
			j++
		}
	}
	return len(r1) < len(r2)
}

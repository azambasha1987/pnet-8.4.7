package dockerext

import (
	"bytes"
	"context"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestValidateImageAndContainer(t *testing.T) {
	repo, tag, err := ValidateImageRef("MyOrg/Custom-FRR", "v2.1")
	if err != nil || repo != "myorg/custom-frr" || tag != "v2.1" {
		t.Fatalf("unexpected result: %s:%s err=%v", repo, tag, err)
	}
	if _, _, err := ValidateImageRef("../bad", "latest"); err == nil {
		t.Fatal("expected traversal rejection")
	}
	if _, err := ValidateContainerName("docker1;rm -rf /"); err == nil {
		t.Fatal("expected container name injection rejection")
	}
}

func TestStreamExportRawTarMock(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !strings.Contains(r.URL.Path, "/images/") {
			http.NotFound(w, r)
			return
		}
		_, _ = w.Write([]byte("MOCKTARPAYLOAD"))
	}))
	defer srv.Close()

	addr := strings.TrimPrefix(srv.URL, "http://")
	c := &Client{
		httpClient: &http.Client{
			Transport: &http.Transport{
				DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
					return (&net.Dialer{}).DialContext(ctx, "tcp", addr)
				},
			},
		},
	}
	var out bytes.Buffer
	if err := c.StreamExport(context.Background(), "alpine:latest", false, &out); err != nil {
		t.Fatalf("StreamExport failed: %v", err)
	}
	if out.String() != "MOCKTARPAYLOAD" {
		t.Fatalf("unexpected exported stream: %q", out.String())
	}
}

func TestStreamExportMissingImage404(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.NotFound(w, r)
	}))
	defer srv.Close()

	addr := strings.TrimPrefix(srv.URL, "http://")
	c := &Client{
		httpClient: &http.Client{
			Transport: &http.Transport{
				DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
					return (&net.Dialer{}).DialContext(ctx, "tcp", addr)
				},
			},
		},
	}
	var out bytes.Buffer
	err := c.StreamExport(context.Background(), "missing/img:v1", false, &out)
	if err == nil || !strings.Contains(err.Error(), "not found") {
		t.Fatalf("expected 404 image not found error, got %v", err)
	}
}

func TestValidateImageWithRegistryPort(t *testing.T) {
	repo, tag, err := ValidateImageRef("localhost:5000/custom/frr", "lab1")
	if err != nil || repo != "localhost:5000/custom/frr" || tag != "lab1" {
		t.Fatalf("expected registry port accepted, got %s:%s err=%v", repo, tag, err)
	}
}

func TestStreamImportJSONErrorOnHTTP200(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"errorDetail":{"message":"corrupt tar"},"error":"corrupt tar"}` + "\n"))
	}))
	defer srv.Close()

	addr := strings.TrimPrefix(srv.URL, "http://")
	c := &Client{
		httpClient: &http.Client{
			Transport: &http.Transport{
				DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
					return (&net.Dialer{}).DialContext(ctx, "tcp", addr)
				},
			},
		},
	}
	err := c.StreamImport(context.Background(), false, strings.NewReader("BAD"))
	if err == nil || !strings.Contains(err.Error(), "corrupt tar") {
		t.Fatalf("expected JSON stream error on HTTP 200, got %v", err)
	}
}

func TestValidateDinDFlagsClean(t *testing.T) {
	if err := EnsureTemplateForImage("custom/dindtest", "bogus-tier"); err == nil {
		t.Fatal("expected unknown tier rejection")
	}
	if s1, s2 := deriveTemplateStem("org1/app"), deriveTemplateStem("org2/app"); s1 == s2 {
		t.Fatalf("expected distinct template stems across namespaces, got %s == %s", s1, s2)
	}
}

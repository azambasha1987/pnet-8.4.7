package provider

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	tfprovider "github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/resource"
)

func TestProviderContractMatchesSchemaJSON(t *testing.T) {
	p := New("2.1.4-8.4.7")()
	var sc struct {
		Version     string   `json:"version"`
		Resources   []string `json:"resources"`
		DataSources []string `json:"data_sources"`
	}
	if err := json.Unmarshal([]byte(SchemaJSON()), &sc); err != nil {
		t.Fatalf("SchemaJSON: %v", err)
	}
	if sc.Version != "2.1.4-8.4.7" {
		t.Fatalf("unexpected version %q", sc.Version)
	}
	resList := p.Resources(context.Background())
	if len(resList) != len(sc.Resources) {
		t.Fatalf("resources count mismatch: registered=%d schema=%d", len(resList), len(sc.Resources))
	}
	for _, rf := range resList {
		r := rf()
		var sr resource.SchemaResponse
		r.Schema(context.Background(), resource.SchemaRequest{}, &sr)
		if sr.Diagnostics.HasError() {
			t.Fatalf("resource schema error: %v", sr.Diagnostics)
		}
	}
	dsList := p.DataSources(context.Background())
	if len(dsList) != len(sc.DataSources) {
		t.Fatalf("data_sources count mismatch: registered=%d schema=%d", len(dsList), len(sc.DataSources))
	}
	for _, df := range dsList {
		d := df()
		var sd datasource.SchemaResponse
		d.Schema(context.Background(), datasource.SchemaRequest{}, &sd)
		if sd.Diagnostics.HasError() {
			t.Fatalf("data source schema error: %v", sd.Diagnostics)
		}
	}
	var pr tfprovider.SchemaResponse
	p.Schema(context.Background(), tfprovider.SchemaRequest{}, &pr)
	if pr.Diagnostics.HasError() {
		t.Fatalf("provider schema error: %v", pr.Diagnostics)
	}
}

func TestClientDoJSON(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer pnl_pat_test" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		_, _ = w.Write([]byte(`{"data":{"ok":true}}`))
	}))
	defer srv.Close()
	c := NewClient(Config{Address: srv.URL, Token: "pnl_pat_test"})
	out, err := c.DoJSON(context.Background(), "GET", "/api/v2/wireless/links/1", nil)
	if err != nil {
		t.Fatalf("DoJSON: %v", err)
	}
	if d, ok := out["data"].(map[string]any); !ok || d["ok"] != true {
		t.Fatalf("unexpected payload: %+v", out)
	}
}

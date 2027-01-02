package provider

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	tfprovider "github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/tfsdk"
	"github.com/hashicorp/terraform-plugin-go/tftypes"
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

func TestClientDoText(t *testing.T) {
	var gotAuth, gotCT, gotBody string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		gotAuth = r.Header.Get("Authorization")
		gotCT = r.Header.Get("Content-Type")
		b, _ := io.ReadAll(r.Body)
		gotBody = string(b)
		if r.URL.Path == "/err" {
			w.WriteHeader(http.StatusBadRequest)
			_, _ = w.Write([]byte("bad spec"))
			return
		}
		_, _ = w.Write([]byte("lab:\n  name: campus\n"))
	}))
	defer srv.Close()

	c := NewClient(Config{Address: srv.URL, Token: "pnl_pat_txt"})
	out, err := c.DoText(context.Background(), "POST", "/api/v2/labs/import", "lab:\n  name: campus\n", "application/x-yaml")
	if err != nil {
		t.Fatalf("DoText: %v", err)
	}
	if gotAuth != "Bearer pnl_pat_txt" || gotCT != "application/x-yaml" || gotBody != "lab:\n  name: campus\n" {
		t.Fatalf("unexpected request: auth=%q ct=%q body=%q", gotAuth, gotCT, gotBody)
	}
	if out != "lab:\n  name: campus\n" {
		t.Fatalf("unexpected response: %q", out)
	}
	if _, err := c.DoText(context.Background(), "GET", "/err", "", ""); err == nil || !strings.Contains(err.Error(), "HTTP 400") {
		t.Fatalf("expected HTTP 400 error, got %v", err)
	}
}

func TestLabResourceAndTestbedDataSource(t *testing.T) {
	ctx := context.Background()
	var importQuery, importCT, importBody, exportPath string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == "POST" && r.URL.Path == "/api/v2/labs/import":
			importQuery = r.URL.RawQuery
			importCT = r.Header.Get("Content-Type")
			b, _ := io.ReadAll(r.Body)
			importBody = string(b)
			w.WriteHeader(http.StatusCreated)
			_, _ = w.Write([]byte(`{"data":{"id":"lab-101","name":"campus"}}`))
		case r.Method == "GET" && r.URL.Path == "/api/v2/labs/lab-101/export":
			exportPath = r.URL.String()
			w.Header().Set("Content-Type", "application/x-yaml")
			_, _ = w.Write([]byte("lab:\n  name: campus\n"))
		case r.Method == "GET" && r.URL.Path == "/api/v2/sessions/1/testbed":
			w.Header().Set("Content-Type", "text/plain")
			_, _ = w.Write([]byte("[pnetlab]\nR1 ansible_host=10.0.0.1\n"))
		default:
			w.WriteHeader(http.StatusNotFound)
		}
	}))
	defer srv.Close()

	client := NewClient(Config{Address: srv.URL, Token: "pnl_pat_tf"})

	// 1. Test pnetlab_lab Create / Read / Update
	r := NewLabResource().(*labResource)
	var rSchemaResp resource.SchemaResponse
	r.Schema(ctx, resource.SchemaRequest{}, &rSchemaResp)
	var rCfgResp resource.ConfigureResponse
	r.Configure(ctx, resource.ConfigureRequest{ProviderData: client}, &rCfgResp)
	if rCfgResp.Diagnostics.HasError() {
		t.Fatalf("lab Configure: %v", rCfgResp.Diagnostics)
	}

	rawSpec := "lab:\n  name: campus\n"
	labObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"id":     tftypes.String,
		"path":   tftypes.String,
		"format": tftypes.String,
		"spec":   tftypes.String,
	}}
	planVal := tftypes.NewValue(labObjType, map[string]tftypes.Value{
		"id":     tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"path":   tftypes.NewValue(tftypes.String, "/CI/campus.unl"),
		"format": tftypes.NewValue(tftypes.String, "pnet-yaml"),
		"spec":   tftypes.NewValue(tftypes.String, rawSpec),
	})

	createResp := &resource.CreateResponse{
		State: tfsdk.State{Schema: rSchemaResp.Schema},
	}
	r.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Schema: rSchemaResp.Schema, Raw: planVal}}, createResp)
	if createResp.Diagnostics.HasError() {
		t.Fatalf("lab Create: %v", createResp.Diagnostics)
	}
	if !strings.Contains(importQuery, "format=pnet-yaml") || !strings.Contains(importQuery, "save=1") || !strings.Contains(importQuery, "path=%2FCI%2Fcampus.unl") {
		t.Fatalf("unexpected import query: %q", importQuery)
	}
	if importCT != "application/x-yaml" || importBody != rawSpec {
		t.Fatalf("expected raw YAML body, got ct=%q body=%q", importCT, importBody)
	}
	var st labModel
	if diags := createResp.State.Get(ctx, &st); diags.HasError() {
		t.Fatalf("state get: %v", diags)
	}
	if st.ID.ValueString() != "lab-101" {
		t.Fatalf("expected ID lab-101, got %q", st.ID.ValueString())
	}

	readResp := &resource.ReadResponse{
		State: createResp.State,
	}
	r.Read(ctx, resource.ReadRequest{State: createResp.State}, readResp)
	if readResp.Diagnostics.HasError() {
		t.Fatalf("lab Read: %v", readResp.Diagnostics)
	}
	if !strings.Contains(exportPath, "/api/v2/labs/lab-101/export") {
		t.Fatalf("unexpected export path: %q", exportPath)
	}

	updResp := &resource.UpdateResponse{
		State: tfsdk.State{Schema: rSchemaResp.Schema},
	}
	updPlan := tftypes.NewValue(labObjType, map[string]tftypes.Value{
		"id":     tftypes.NewValue(tftypes.String, "lab-101"),
		"path":   tftypes.NewValue(tftypes.String, "/CI/campus.unl"),
		"format": tftypes.NewValue(tftypes.String, "pnet-yaml"),
		"spec":   tftypes.NewValue(tftypes.String, rawSpec),
	})
	r.Update(ctx, resource.UpdateRequest{Plan: tfsdk.Plan{Schema: rSchemaResp.Schema, Raw: updPlan}, State: createResp.State}, updResp)
	if updResp.Diagnostics.HasError() {
		t.Fatalf("lab Update: %v", updResp.Diagnostics)
	}

	// 2. Test pnetlab_testbed Read
	ds := NewTestbedDataSource().(*testbedDS)
	var dsSchemaResp datasource.SchemaResponse
	ds.Schema(ctx, datasource.SchemaRequest{}, &dsSchemaResp)
	var dsCfgResp datasource.ConfigureResponse
	ds.Configure(ctx, datasource.ConfigureRequest{ProviderData: client}, &dsCfgResp)
	if dsCfgResp.Diagnostics.HasError() {
		t.Fatalf("testbed Configure: %v", dsCfgResp.Diagnostics)
	}

	dsObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"session_id":  tftypes.String,
		"format":      tftypes.String,
		"result_json": tftypes.String,
	}}
	cfgVal := tftypes.NewValue(dsObjType, map[string]tftypes.Value{
		"session_id":  tftypes.NewValue(tftypes.String, "1"),
		"format":      tftypes.NewValue(tftypes.String, "ansible"),
		"result_json": tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
	})
	dsReadResp := &datasource.ReadResponse{
		State: tfsdk.State{Schema: dsSchemaResp.Schema},
	}
	ds.Read(ctx, datasource.ReadRequest{Config: tfsdk.Config{Schema: dsSchemaResp.Schema, Raw: cfgVal}}, dsReadResp)
	if dsReadResp.Diagnostics.HasError() {
		t.Fatalf("testbed Read: %v", dsReadResp.Diagnostics)
	}
	var tbModel testbedModel
	if diags := dsReadResp.State.Get(ctx, &tbModel); diags.HasError() {
		t.Fatalf("testbed state get: %v", diags)
	}
	var parsedTB map[string]string
	if err := json.Unmarshal([]byte(tbModel.ResultJSON.ValueString()), &parsedTB); err != nil {
		t.Fatalf("invalid result_json %q: %v", tbModel.ResultJSON.ValueString(), err)
	}
	if parsedTB["inventory"] != "[pnetlab]\nR1 ansible_host=10.0.0.1\n" {
		t.Fatalf("unexpected inventory %+v", parsedTB)
	}
}

func TestExamplesMainTFMatchesProviderSchemas(t *testing.T) {
	ctx := context.Background()
	tfBytes, err := os.ReadFile(filepath.Join("..", "..", "examples", "main.tf"))
	if err != nil {
		t.Fatalf("read examples/main.tf: %v", err)
	}
	tfText := string(tfBytes)
	if !strings.Contains(tfText, `source  = "registry.terraform.io/pnetlab/pnetlab"`) {
		t.Fatalf("examples/main.tf must reference registry.terraform.io/pnetlab/pnetlab")
	}
	if strings.Contains(tfText, "skip_verify") {
		t.Fatalf("examples/main.tf must not contain obsolete skip_verify")
	}

	p := New("2.1.4-8.4.7")()
	var pSchema tfprovider.SchemaResponse
	p.Schema(ctx, tfprovider.SchemaRequest{}, &pSchema)

	resSchemas := map[string]map[string]bool{}
	for _, rf := range p.Resources(ctx) {
		r := rf()
		var md resource.MetadataResponse
		r.Metadata(ctx, resource.MetadataRequest{ProviderTypeName: "pnetlab"}, &md)
		var sr resource.SchemaResponse
		r.Schema(ctx, resource.SchemaRequest{}, &sr)
		attrs := map[string]bool{}
		for k := range sr.Schema.Attributes {
			attrs[k] = true
		}
		resSchemas[md.TypeName] = attrs
	}
	dsSchemas := map[string]map[string]bool{}
	for _, df := range p.DataSources(ctx) {
		d := df()
		var md datasource.MetadataResponse
		d.Metadata(ctx, datasource.MetadataRequest{ProviderTypeName: "pnetlab"}, &md)
		var sd datasource.SchemaResponse
		d.Schema(ctx, datasource.SchemaRequest{}, &sd)
		attrs := map[string]bool{}
		for k := range sd.Schema.Attributes {
			attrs[k] = true
		}
		dsSchemas[md.TypeName] = attrs
	}

	// Parse top-level blocks and top-level attributes inside provider/resource/data blocks
	blockStartRe := regexp.MustCompile(`^(provider|resource|data)\s+"([^"]+)"(?:\s+"([^"]+)")?\s*\{`)
	attrRe := regexp.MustCompile(`^([a-zA-Z0-9_]+)\s*=`)
	lines := strings.Split(tfText, "\n")
	depth := 0
	curKind, curType := "", ""
	for i, rawLine := range lines {
		line := strings.TrimSpace(rawLine)
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		if depth == 0 {
			if m := blockStartRe.FindStringSubmatch(line); m != nil {
				curKind, curType = m[1], m[2]
				switch curKind {
				case "resource":
					if _, ok := resSchemas[curType]; !ok {
						t.Fatalf("line %d: unknown resource %q", i+1, curType)
					}
				case "data":
					if _, ok := dsSchemas[curType]; !ok {
						t.Fatalf("line %d: unknown data source %q", i+1, curType)
					}
				}
			}
		} else if depth == 1 && curKind != "" {
			if m := attrRe.FindStringSubmatch(line); m != nil {
				attr := m[1]
				switch curKind {
				case "provider":
					if _, ok := pSchema.Schema.Attributes[attr]; !ok {
						t.Fatalf("line %d: unknown provider attribute %q", i+1, attr)
					}
				case "resource":
					if !resSchemas[curType][attr] {
						t.Fatalf("line %d: unknown attribute %q for resource %s", i+1, attr, curType)
					}
				case "data":
					if !dsSchemas[curType][attr] {
						t.Fatalf("line %d: unknown attribute %q for data source %s", i+1, attr, curType)
					}
				}
			}
		}
		depth += strings.Count(line, "{") - strings.Count(line, "}")
		if depth <= 0 {
			depth = 0
			curKind, curType = "", ""
		}
	}
	if !strings.Contains(tfText, `data.pnetlab_lab_size.campus.result_json`) {
		t.Fatalf("examples/main.tf output must reference data.pnetlab_lab_size.campus.result_json")
	}

	// Cross-check jsondecode(data.pnetlab_lab_size.*.result_json)["..."] keys against labspec.SizeReport
	labspecBytes, err := os.ReadFile(filepath.Join("..", "..", "..", "..", "go", "internal", "labspec", "labspec.go"))
	if err != nil {
		t.Fatalf("read labspec.go: %v", err)
	}
	srMatch := regexp.MustCompile(`type SizeReport struct \{([\s\S]*?)\n\}`).FindStringSubmatch(string(labspecBytes))
	if srMatch == nil {
		t.Fatalf("could not find type SizeReport in labspec.go")
	}
	sizeFields := map[string]bool{}
	tagRe := regexp.MustCompile("`json:\"([a-zA-Z0-9_]+)(?:,omitempty)?\"`")
	for _, m := range tagRe.FindAllStringSubmatch(srMatch[1], -1) {
		sizeFields[m[1]] = true
	}
	keyRe := regexp.MustCompile(`jsondecode\(data\.pnetlab_lab_size\.[^)]+\.result_json\)\["([^"]+)"\]`)
	keys := keyRe.FindAllStringSubmatch(tfText, -1)
	if len(keys) == 0 {
		t.Fatalf("expected at least one jsondecode(data.pnetlab_lab_size.*.result_json)[...] reference in examples/main.tf")
	}
	for _, km := range keys {
		if !sizeFields[km[1]] {
			t.Fatalf("examples/main.tf accesses unknown SizeReport key %q (valid: %v)", km[1], sizeFields)
		}
	}
}

func TestPathEscapingInResourcesAndDataSources(t *testing.T) {
	ctx := context.Background()
	var reqPaths []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		reqPaths = append(reqPaths, r.URL.EscapedPath())
		_, _ = w.Write([]byte(`{"data":{}}`))
	}))
	defer srv.Close()
	client := NewClient(Config{Address: srv.URL, Token: "pnl_pat_esc"})
	badID := "1/../admin"
	badLink := "l/2"

	// Data sources: l3DS, wlLinksDS, wlHeatDS
	sessionObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"session_id":  tftypes.String,
		"result_json": tftypes.String,
	}}
	sessionCfgVal := tftypes.NewValue(sessionObjType, map[string]tftypes.Value{
		"session_id":  tftypes.NewValue(tftypes.String, badID),
		"result_json": tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
	})
	for _, df := range []func() datasource.DataSource{NewLayer3AddressesDataSource, NewWirelessLinksDataSource, NewWirelessHeatmapDataSource} {
		ds := df()
		var sr datasource.SchemaResponse
		ds.Schema(ctx, datasource.SchemaRequest{}, &sr)
		var cr datasource.ConfigureResponse
		ds.(datasource.DataSourceWithConfigure).Configure(ctx, datasource.ConfigureRequest{ProviderData: client}, &cr)
		rr := &datasource.ReadResponse{State: tfsdk.State{Schema: sr.Schema}}
		ds.Read(ctx, datasource.ReadRequest{Config: tfsdk.Config{Schema: sr.Schema, Raw: sessionCfgVal}}, rr)
		if rr.Diagnostics.HasError() {
			t.Fatalf("ds Read error: %v", rr.Diagnostics)
		}
	}

	// Resources: linkConditionResource, wirelessModelResource, wirelessObstacleResource, truthPollerResource
	lc := NewLinkConditionResource().(*linkConditionResource)
	var lcSR resource.SchemaResponse
	lc.Schema(ctx, resource.SchemaRequest{}, &lcSR)
	lc.Configure(ctx, resource.ConfigureRequest{ProviderData: client}, &resource.ConfigureResponse{})
	lcObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"id":         tftypes.String,
		"session_id": tftypes.String,
		"link_id":    tftypes.String,
		"iface":      tftypes.String,
		"enabled":    tftypes.Bool,
		"delay_ms":   tftypes.Number,
		"jitter_ms":  tftypes.Number,
		"loss_pct":   tftypes.Number,
		"rate_kbps":  tftypes.Number,
	}}
	lcPlan := tftypes.NewValue(lcObjType, map[string]tftypes.Value{
		"id":         tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"session_id": tftypes.NewValue(tftypes.String, badID),
		"link_id":    tftypes.NewValue(tftypes.String, badLink),
		"iface":      tftypes.NewValue(tftypes.String, ""),
		"enabled":    tftypes.NewValue(tftypes.Bool, true),
		"delay_ms":   tftypes.NewValue(tftypes.Number, 0),
		"jitter_ms":  tftypes.NewValue(tftypes.Number, 0),
		"loss_pct":   tftypes.NewValue(tftypes.Number, nil),
		"rate_kbps":  tftypes.NewValue(tftypes.Number, 0),
	})
	lcCreateResp := &resource.CreateResponse{State: tfsdk.State{Schema: lcSR.Schema}}
	lc.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Schema: lcSR.Schema, Raw: lcPlan}}, lcCreateResp)
	if lcCreateResp.Diagnostics.HasError() {
		t.Fatalf("linkCondition Create: %v", lcCreateResp.Diagnostics)
	}

	wm := NewWirelessModelResource().(*wirelessModelResource)
	var wmSR resource.SchemaResponse
	wm.Schema(ctx, resource.SchemaRequest{}, &wmSR)
	wm.Configure(ctx, resource.ConfigureRequest{ProviderData: client}, &resource.ConfigureResponse{})
	wmObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"id":         tftypes.String,
		"session_id": tftypes.String,
		"model_json": tftypes.String,
	}}
	wmPlan := tftypes.NewValue(wmObjType, map[string]tftypes.Value{
		"id":         tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"session_id": tftypes.NewValue(tftypes.String, badID),
		"model_json": tftypes.NewValue(tftypes.String, `{"band":"5"}`),
	})
	wmCreateResp := &resource.CreateResponse{State: tfsdk.State{Schema: wmSR.Schema}}
	wm.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Schema: wmSR.Schema, Raw: wmPlan}}, wmCreateResp)
	if wmCreateResp.Diagnostics.HasError() {
		t.Fatalf("wirelessModel Create: %v", wmCreateResp.Diagnostics)
	}

	wo := NewWirelessObstacleResource().(*wirelessObstacleResource)
	var woSR resource.SchemaResponse
	wo.Schema(ctx, resource.SchemaRequest{}, &woSR)
	wo.Configure(ctx, resource.ConfigureRequest{ProviderData: client}, &resource.ConfigureResponse{})
	woObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"id":          tftypes.String,
		"session_id":  tftypes.String,
		"obstacle_id": tftypes.String,
		"kind":        tftypes.String,
		"loss_db":     tftypes.Number,
		"x1":          tftypes.Number,
		"y1":          tftypes.Number,
		"x2":          tftypes.Number,
		"y2":          tftypes.Number,
	}}
	woPlan := tftypes.NewValue(woObjType, map[string]tftypes.Value{
		"id":          tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"session_id":  tftypes.NewValue(tftypes.String, badID),
		"obstacle_id": tftypes.NewValue(tftypes.String, "w1"),
		"kind":        tftypes.NewValue(tftypes.String, "wall"),
		"loss_db":     tftypes.NewValue(tftypes.Number, 6.0),
		"x1":          tftypes.NewValue(tftypes.Number, 0.0),
		"y1":          tftypes.NewValue(tftypes.Number, 0.0),
		"x2":          tftypes.NewValue(tftypes.Number, 10.0),
		"y2":          tftypes.NewValue(tftypes.Number, 0.0),
	})
	woCreateResp := &resource.CreateResponse{State: tfsdk.State{Schema: woSR.Schema}}
	wo.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Schema: woSR.Schema, Raw: woPlan}}, woCreateResp)
	if woCreateResp.Diagnostics.HasError() {
		t.Fatalf("wirelessObstacle Create: %v", woCreateResp.Diagnostics)
	}

	tp := NewTruthPollerResource().(*truthPollerResource)
	var tpSR resource.SchemaResponse
	tp.Schema(ctx, resource.SchemaRequest{}, &tpSR)
	tp.Configure(ctx, resource.ConfigureRequest{ProviderData: client}, &resource.ConfigureResponse{})
	tpObjType := tftypes.Object{AttributeTypes: map[string]tftypes.Type{
		"id":         tftypes.String,
		"session_id": tftypes.String,
		"node_id":    tftypes.String,
		"role":       tftypes.String,
		"ifc":        tftypes.String,
		"target":     tftypes.String,
		"interval_s": tftypes.Number,
		"enabled":    tftypes.Bool,
	}}
	tpPlan := tftypes.NewValue(tpObjType, map[string]tftypes.Value{
		"id":         tftypes.NewValue(tftypes.String, tftypes.UnknownValue),
		"session_id": tftypes.NewValue(tftypes.String, badID),
		"node_id":    tftypes.NewValue(tftypes.String, "1"),
		"role":       tftypes.NewValue(tftypes.String, "sta"),
		"ifc":        tftypes.NewValue(tftypes.String, "wlan0"),
		"target":     tftypes.NewValue(tftypes.String, ""),
		"interval_s": tftypes.NewValue(tftypes.Number, 30),
		"enabled":    tftypes.NewValue(tftypes.Bool, true),
	})
	tpCreateResp := &resource.CreateResponse{State: tfsdk.State{Schema: tpSR.Schema}}
	tp.Create(ctx, resource.CreateRequest{Plan: tfsdk.Plan{Schema: tpSR.Schema, Raw: tpPlan}}, tpCreateResp)
	if tpCreateResp.Diagnostics.HasError() {
		t.Fatalf("truthPoller Create: %v", tpCreateResp.Diagnostics)
	}

	if len(reqPaths) != 8 {
		t.Fatalf("expected 8 requests, got %d (%v)", len(reqPaths), reqPaths)
	}
	for _, pth := range reqPaths {
		if !strings.Contains(pth, "1%2F..%2Fadmin") {
			t.Fatalf("expected PathEscaped session_id in %q", pth)
		}
		if strings.Contains(pth, "/../") {
			t.Fatalf("raw path traversal segment leaked in %q", pth)
		}
	}
	if !strings.Contains(reqPaths[3], "l%2F2") {
		t.Fatalf("expected PathEscaped link_id in %q", reqPaths[3])
	}
}

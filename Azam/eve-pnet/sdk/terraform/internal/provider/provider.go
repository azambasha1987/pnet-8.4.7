package provider

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	tfprovider "github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/provider/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

// Config holds connection settings for the PNetLab Terraform / OpenTofu provider.
type Config struct {
	Address    string
	Token      string
	SkipVerify bool
}

// Client is a pure-stdlib REST API v2 client backing all provider resources and data sources.
type Client struct {
	cfg  Config
	http *http.Client
}

func NewClient(cfg Config) *Client {
	tr := &http.Transport{
		TLSClientConfig: &tls.Config{InsecureSkipVerify: cfg.SkipVerify}, // #nosec G402 user-controlled lab CA option
	}
	return &Client{
		cfg:  Config{Address: strings.TrimRight(cfg.Address, "/"), Token: cfg.Token, SkipVerify: cfg.SkipVerify},
		http: &http.Client{Transport: tr, Timeout: 30 * time.Second},
	}
}

func (c *Client) DoJSON(ctx context.Context, method, path string, body any) (map[string]any, error) {
	var rdr io.Reader
	if body != nil {
		b, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		rdr = bytes.NewReader(b)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.cfg.Address+path, rdr)
	if err != nil {
		return nil, err
	}
	if c.cfg.Token != "" {
		req.Header.Set("Authorization", "Bearer "+c.cfg.Token)
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if resp.StatusCode >= 300 {
		return nil, fmt.Errorf("HTTP %d: %s", resp.StatusCode, string(raw))
	}
	var out map[string]any
	if len(raw) > 0 {
		_ = json.Unmarshal(raw, &out)
	}
	return out, nil
}

func (c *Client) DoText(ctx context.Context, method, path, rawBody, contentType string) (string, error) {
	var rdr io.Reader
	if rawBody != "" {
		rdr = strings.NewReader(rawBody)
	}
	req, err := http.NewRequestWithContext(ctx, method, c.cfg.Address+path, rdr)
	if err != nil {
		return "", err
	}
	if c.cfg.Token != "" {
		req.Header.Set("Authorization", "Bearer "+c.cfg.Token)
	}
	if rawBody != "" && contentType != "" {
		req.Header.Set("Content-Type", contentType)
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	raw, err := io.ReadAll(io.LimitReader(resp.Body, 4<<20))
	if err != nil {
		return "", err
	}
	if resp.StatusCode >= 300 {
		return "", fmt.Errorf("HTTP %d: %s", resp.StatusCode, string(raw))
	}
	return string(raw), nil
}

// SchemaJSON documents the exact resources and data sources registered by PNetLabProvider.
func SchemaJSON() string {
	doc := map[string]any{
		"provider": "pnetlab",
		"version":  "2.1.4-8.4.7",
		"framework": "github.com/hashicorp/terraform-plugin-framework",
		"resources": []string{
			"pnetlab_lab",
			"pnetlab_link_condition",
			"pnetlab_staging",
			"pnetlab_wireless_model",
			"pnetlab_wireless_obstacle",
			"pnetlab_truth_poller",
			"pnetlab_token",
			"pnetlab_webhook",
		},
		"data_sources": []string{
			"pnetlab_lab_size",
			"pnetlab_layer3_addresses",
			"pnetlab_testbed",
			"pnetlab_wireless_links",
			"pnetlab_wireless_heatmap",
		},
	}
	b, _ := json.MarshalIndent(doc, "", "  ")
	return string(b)
}

var _ tfprovider.Provider = &PNetLabProvider{}

// PNetLabProvider implements the HashiCorp Terraform Plugin Framework provider contract.
type PNetLabProvider struct {
	version string
}

type providerModel struct {
	Address    types.String `tfsdk:"address"`
	Token      types.String `tfsdk:"token"`
	SkipVerify types.Bool   `tfsdk:"insecure"`
}

func New(version string) func() tfprovider.Provider {
	return func() tfprovider.Provider { return &PNetLabProvider{version: version} }
}

func (p *PNetLabProvider) Metadata(_ context.Context, _ tfprovider.MetadataRequest, resp *tfprovider.MetadataResponse) {
	resp.TypeName = "pnetlab"
	resp.Version = p.version
}

func (p *PNetLabProvider) Schema(_ context.Context, _ tfprovider.SchemaRequest, resp *tfprovider.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Manage PNetLab Go (8.4.7) labs, link conditioning, staging DAGs, wireless RF models, PATs v2, and webhooks via /api/v2/*.",
		Attributes: map[string]schema.Attribute{
			"address": schema.StringAttribute{
				Optional:    true,
				Description: "Base URL of PNetLab appliance (or env PNETLAB_URL).",
			},
			"token": schema.StringAttribute{
				Optional:    true,
				Sensitive:   true,
				Description: "Scoped PAT v2 bearer token pnl_pat_* (or env PNETLAB_TOKEN).",
			},
			"insecure": schema.BoolAttribute{
				Optional:    true,
				Description: "Skip TLS certificate verification for self-signed lab appliances (or env PNETLAB_INSECURE).",
			},
		},
	}
}

func (p *PNetLabProvider) Configure(ctx context.Context, req tfprovider.ConfigureRequest, resp *tfprovider.ConfigureResponse) {
	var cfg providerModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &cfg)...)
	if resp.Diagnostics.HasError() {
		return
	}
	addr := strings.TrimSpace(os.Getenv("PNETLAB_URL"))
	if !cfg.Address.IsNull() && !cfg.Address.IsUnknown() {
		addr = strings.TrimSpace(cfg.Address.ValueString())
	}
	tok := strings.TrimSpace(os.Getenv("PNETLAB_TOKEN"))
	if !cfg.Token.IsNull() && !cfg.Token.IsUnknown() {
		tok = strings.TrimSpace(cfg.Token.ValueString())
	}
	insecure, _ := strconv.ParseBool(os.Getenv("PNETLAB_INSECURE"))
	if !cfg.SkipVerify.IsNull() && !cfg.SkipVerify.IsUnknown() {
		insecure = cfg.SkipVerify.ValueBool()
	}
	if addr == "" {
		resp.Diagnostics.AddError("Missing PNetLab address", "Set provider attribute 'address' or environment variable PNETLAB_URL.")
		return
	}
	client := NewClient(Config{Address: addr, Token: tok, SkipVerify: insecure})
	resp.ResourceData = client
	resp.DataSourceData = client
}

func (p *PNetLabProvider) Resources(_ context.Context) []func() resource.Resource {
	return []func() resource.Resource{
		NewLabResource,
		NewLinkConditionResource,
		NewStagingResource,
		NewWirelessModelResource,
		NewWirelessObstacleResource,
		NewTruthPollerResource,
		NewTokenResource,
		NewWebhookResource,
	}
}

func (p *PNetLabProvider) DataSources(_ context.Context) []func() datasource.DataSource {
	return []func() datasource.DataSource{
		NewLabSizeDataSource,
		NewLayer3AddressesDataSource,
		NewTestbedDataSource,
		NewWirelessLinksDataSource,
		NewWirelessHeatmapDataSource,
	}
}

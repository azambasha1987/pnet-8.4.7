package provider

import (
	"context"
	"encoding/json"
	"net/url"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	"github.com/hashicorp/terraform-plugin-framework/datasource/schema"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

func marshalData(out map[string]any) string {
	if out == nil {
		return "{}"
	}
	b, _ := json.Marshal(out["data"])
	return string(b)
}

// --- pnetlab_lab_size ---
type labSizeDS struct{ client *Client }
type labSizeModel struct {
	Spec       types.String `tfsdk:"spec"`
	Format     types.String `tfsdk:"format"`
	ResultJSON types.String `tfsdk:"result_json"`
}

func NewLabSizeDataSource() datasource.DataSource { return &labSizeDS{} }
func (d *labSizeDS) Metadata(_ context.Context, req datasource.MetadataRequest, resp *datasource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_lab_size"
}
func (d *labSizeDS) Schema(_ context.Context, _ datasource.SchemaRequest, resp *datasource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Compute KSM-aware RAM/disk sizing for a lab spec.",
		Attributes: map[string]schema.Attribute{
			"spec":        schema.StringAttribute{Required: true},
			"format":      schema.StringAttribute{Optional: true},
			"result_json": schema.StringAttribute{Computed: true},
		},
	}
}
func (d *labSizeDS) Configure(_ context.Context, req datasource.ConfigureRequest, _ *datasource.ConfigureResponse) {
	if req.ProviderData != nil {
		d.client, _ = getClient(req.ProviderData)
	}
}
func (d *labSizeDS) Read(ctx context.Context, req datasource.ReadRequest, resp *datasource.ReadResponse) {
	var m labSizeModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	fmtStr := "auto"
	if !m.Format.IsNull() && m.Format.ValueString() != "" {
		fmtStr = m.Format.ValueString()
	}
	out, err := d.client.DoJSON(ctx, "POST", "/api/v2/labs/size", map[string]any{"spec": m.Spec.ValueString(), "format": fmtStr})
	if err != nil {
		resp.Diagnostics.AddError("Lab size failed", err.Error())
		return
	}
	m.ResultJSON = types.StringValue(marshalData(out))
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}

// --- pnetlab_layer3_addresses ---
type l3DS struct{ client *Client }
type sessionJSONModel struct {
	SessionID  types.String `tfsdk:"session_id"`
	ResultJSON types.String `tfsdk:"result_json"`
}

func NewLayer3AddressesDataSource() datasource.DataSource { return &l3DS{} }
func (d *l3DS) Metadata(_ context.Context, req datasource.MetadataRequest, resp *datasource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_layer3_addresses"
}
func (d *l3DS) Schema(_ context.Context, _ datasource.SchemaRequest, resp *datasource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Read passively snooped DHCPv4/ARP/ICMPv6 addresses.",
		Attributes: map[string]schema.Attribute{
			"session_id":  schema.StringAttribute{Required: true},
			"result_json": schema.StringAttribute{Computed: true},
		},
	}
}
func (d *l3DS) Configure(_ context.Context, req datasource.ConfigureRequest, _ *datasource.ConfigureResponse) {
	if req.ProviderData != nil {
		d.client, _ = getClient(req.ProviderData)
	}
}
func (d *l3DS) Read(ctx context.Context, req datasource.ReadRequest, resp *datasource.ReadResponse) {
	var m sessionJSONModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	out, err := d.client.DoJSON(ctx, "GET", "/api/v2/sessions/"+url.PathEscape(m.SessionID.ValueString())+"/layer3_addresses", nil)
	if err != nil {
		resp.Diagnostics.AddError("L3 lookup failed", err.Error())
		return
	}
	m.ResultJSON = types.StringValue(marshalData(out))
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}

// --- pnetlab_testbed ---
type testbedDS struct{ client *Client }
type testbedModel struct {
	SessionID  types.String `tfsdk:"session_id"`
	Format     types.String `tfsdk:"format"`
	ResultJSON types.String `tfsdk:"result_json"`
}

func NewTestbedDataSource() datasource.DataSource { return &testbedDS{} }
func (d *testbedDS) Metadata(_ context.Context, req datasource.MetadataRequest, resp *datasource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_testbed"
}
func (d *testbedDS) Schema(_ context.Context, _ datasource.SchemaRequest, resp *datasource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Generate pyats/nornir/ansible/sshconfig testbed inventory.",
		Attributes: map[string]schema.Attribute{
			"session_id":  schema.StringAttribute{Required: true},
			"format":      schema.StringAttribute{Optional: true},
			"result_json": schema.StringAttribute{Computed: true},
		},
	}
}
func (d *testbedDS) Configure(_ context.Context, req datasource.ConfigureRequest, _ *datasource.ConfigureResponse) {
	if req.ProviderData != nil {
		d.client, _ = getClient(req.ProviderData)
	}
}
func (d *testbedDS) Read(ctx context.Context, req datasource.ReadRequest, resp *datasource.ReadResponse) {
	var m testbedModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	fmtStr := "ansible"
	if !m.Format.IsNull() && m.Format.ValueString() != "" {
		fmtStr = m.Format.ValueString()
	}
	txt, err := d.client.DoText(ctx, "GET", "/api/v2/sessions/"+url.PathEscape(m.SessionID.ValueString())+"/testbed?format="+url.QueryEscape(fmtStr), "", "")
	if err != nil {
		resp.Diagnostics.AddError("Testbed fetch failed", err.Error())
		return
	}
	m.ResultJSON = types.StringValue(marshalData(map[string]any{"data": map[string]any{"inventory": txt}}))
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}

// --- pnetlab_wireless_links ---
type wlLinksDS struct{ client *Client }

func NewWirelessLinksDataSource() datasource.DataSource { return &wlLinksDS{} }
func (d *wlLinksDS) Metadata(_ context.Context, req datasource.MetadataRequest, resp *datasource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_wireless_links"
}
func (d *wlLinksDS) Schema(_ context.Context, _ datasource.SchemaRequest, resp *datasource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Read live AP<->STA wireless links & truth divergence.",
		Attributes: map[string]schema.Attribute{
			"session_id":  schema.StringAttribute{Required: true},
			"result_json": schema.StringAttribute{Computed: true},
		},
	}
}
func (d *wlLinksDS) Configure(_ context.Context, req datasource.ConfigureRequest, _ *datasource.ConfigureResponse) {
	if req.ProviderData != nil {
		d.client, _ = getClient(req.ProviderData)
	}
}
func (d *wlLinksDS) Read(ctx context.Context, req datasource.ReadRequest, resp *datasource.ReadResponse) {
	var m sessionJSONModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	out, err := d.client.DoJSON(ctx, "GET", "/api/v2/wireless/links/"+url.PathEscape(m.SessionID.ValueString()), nil)
	if err != nil {
		resp.Diagnostics.AddError("Wireless links fetch failed", err.Error())
		return
	}
	m.ResultJSON = types.StringValue(marshalData(out))
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}

// --- pnetlab_wireless_heatmap ---
type wlHeatDS struct{ client *Client }

func NewWirelessHeatmapDataSource() datasource.DataSource { return &wlHeatDS{} }
func (d *wlHeatDS) Metadata(_ context.Context, req datasource.MetadataRequest, resp *datasource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_wireless_heatmap"
}
func (d *wlHeatDS) Schema(_ context.Context, _ datasource.SchemaRequest, resp *datasource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Compute RSSI/SNR coverage heatmap grid for a session.",
		Attributes: map[string]schema.Attribute{
			"session_id":  schema.StringAttribute{Required: true},
			"result_json": schema.StringAttribute{Computed: true},
		},
	}
}
func (d *wlHeatDS) Configure(_ context.Context, req datasource.ConfigureRequest, _ *datasource.ConfigureResponse) {
	if req.ProviderData != nil {
		d.client, _ = getClient(req.ProviderData)
	}
}
func (d *wlHeatDS) Read(ctx context.Context, req datasource.ReadRequest, resp *datasource.ReadResponse) {
	var m sessionJSONModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	out, err := d.client.DoJSON(ctx, "GET", "/api/v2/wireless/heatmap/"+url.PathEscape(m.SessionID.ValueString()), nil)
	if err != nil {
		resp.Diagnostics.AddError("Wireless heatmap fetch failed", err.Error())
		return
	}
	m.ResultJSON = types.StringValue(marshalData(out))
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}

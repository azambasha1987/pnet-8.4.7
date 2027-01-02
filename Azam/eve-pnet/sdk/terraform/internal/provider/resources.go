package provider

import (
	"context"
	"encoding/json"
	"fmt"
	"net/url"

	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/booldefault"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/int64default"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringdefault"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

func getClient(data any) (*Client, error) {
	if data == nil {
		return nil, fmt.Errorf("provider client not configured")
	}
	c, ok := data.(*Client)
	if !ok {
		return nil, fmt.Errorf("unexpected provider client type %T", data)
	}
	return c, nil
}

// --- pnetlab_lab ---
type labResource struct{ client *Client }
type labModel struct {
	ID     types.String `tfsdk:"id"`
	Path   types.String `tfsdk:"path"`
	Format types.String `tfsdk:"format"`
	Spec   types.String `tfsdk:"spec"`
}

func NewLabResource() resource.Resource { return &labResource{} }
func (r *labResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_lab"
}
func (r *labResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Import and manage a PNetLab topology via /api/v2/labs/import.",
		Attributes: map[string]schema.Attribute{
			"id":     schema.StringAttribute{Computed: true},
			"path":   schema.StringAttribute{Required: true, Description: "Target .unl path relative to /opt/unetlab/labs/."},
			"format": schema.StringAttribute{Optional: true, Computed: true, Default: stringdefault.StaticString("auto")},
			"spec":   schema.StringAttribute{Required: true, Description: "Lab YAML/XML body (pnet-yaml, cml-yaml, clab-yaml, or unl)."},
		},
	}
}
func (r *labResource) Configure(_ context.Context, req resource.ConfigureRequest, resp *resource.ConfigureResponse) {
	if req.ProviderData == nil {
		return
	}
	c, err := getClient(req.ProviderData)
	if err != nil {
		resp.Diagnostics.AddError("Configure error", err.Error())
		return
	}
	r.client = c
}
func labImportPath(format, path string) string {
	q := url.Values{}
	if format != "" {
		q.Set("format", format)
	}
	q.Set("save", "1")
	if path != "" {
		q.Set("path", path)
	}
	return "/api/v2/labs/import?" + q.Encode()
}

func labContentType(format string) string {
	if format == "unl" || format == "xml" {
		return "application/xml"
	}
	return "application/x-yaml"
}

func (r *labResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan labModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	txt, err := r.client.DoText(ctx, "POST", labImportPath(plan.Format.ValueString(), plan.Path.ValueString()), plan.Spec.ValueString(), labContentType(plan.Format.ValueString()))
	if err != nil {
		resp.Diagnostics.AddError("Lab import failed", err.Error())
		return
	}
	var out map[string]any
	if err := json.Unmarshal([]byte(txt), &out); err == nil {
		if d, ok := out["data"].(map[string]any); ok {
			if id, ok := d["id"].(string); ok && id != "" {
				plan.ID = types.StringValue(id)
			}
		}
	}
	if plan.ID.IsNull() || plan.ID.ValueString() == "" {
		plan.ID = plan.Path
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &plan)...)
}
func (r *labResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state labModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if _, err := r.client.DoText(ctx, "GET", "/api/v2/labs/"+url.PathEscape(state.ID.ValueString())+"/export?format=pnet-yaml&path="+url.QueryEscape(state.Path.ValueString()), "", ""); err != nil {
		resp.Diagnostics.AddError("Lab read failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
}
func (r *labResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var plan labModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	txt, err := r.client.DoText(ctx, "POST", labImportPath(plan.Format.ValueString(), plan.Path.ValueString()), plan.Spec.ValueString(), labContentType(plan.Format.ValueString()))
	if err != nil {
		resp.Diagnostics.AddError("Lab update failed", err.Error())
		return
	}
	var out map[string]any
	if err := json.Unmarshal([]byte(txt), &out); err == nil {
		if d, ok := out["data"].(map[string]any); ok {
			if id, ok := d["id"].(string); ok && id != "" {
				plan.ID = types.StringValue(id)
			}
		}
	}
	if plan.ID.IsNull() || plan.ID.ValueString() == "" {
		plan.ID = plan.Path
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &plan)...)
}
func (r *labResource) Delete(_ context.Context, _ resource.DeleteRequest, _ *resource.DeleteResponse) {
	// Stock API v2 intentionally leaves lab XML deletion explicit to prevent accidental lab loss.
}

// --- pnetlab_link_condition ---
type linkConditionResource struct{ client *Client }
type linkConditionModel struct {
	ID        types.String  `tfsdk:"id"`
	SessionID types.String  `tfsdk:"session_id"`
	LinkID    types.String  `tfsdk:"link_id"`
	Iface     types.String  `tfsdk:"iface"`
	Enabled   types.Bool    `tfsdk:"enabled"`
	DelayMs   types.Int64   `tfsdk:"delay_ms"`
	JitterMs  types.Int64   `tfsdk:"jitter_ms"`
	LossPct   types.Float64 `tfsdk:"loss_pct"`
	RateKbps  types.Int64   `tfsdk:"rate_kbps"`
}

func NewLinkConditionResource() resource.Resource { return &linkConditionResource{} }
func (r *linkConditionResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_link_condition"
}
func (r *linkConditionResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Non-destructive kernel tc-netem link conditioning.",
		Attributes: map[string]schema.Attribute{
			"id":         schema.StringAttribute{Computed: true},
			"session_id": schema.StringAttribute{Required: true},
			"link_id":    schema.StringAttribute{Required: true},
			"iface":      schema.StringAttribute{Optional: true},
			"enabled":    schema.BoolAttribute{Optional: true, Computed: true, Default: booldefault.StaticBool(true)},
			"delay_ms":   schema.Int64Attribute{Optional: true, Computed: true, Default: int64default.StaticInt64(0)},
			"jitter_ms":  schema.Int64Attribute{Optional: true, Computed: true, Default: int64default.StaticInt64(0)},
			"loss_pct":   schema.Float64Attribute{Optional: true},
			"rate_kbps":  schema.Int64Attribute{Optional: true, Computed: true, Default: int64default.StaticInt64(0)},
		},
	}
}
func (r *linkConditionResource) Configure(_ context.Context, req resource.ConfigureRequest, resp *resource.ConfigureResponse) {
	if req.ProviderData == nil {
		return
	}
	r.client, _ = getClient(req.ProviderData)
}
func (r *linkConditionResource) apply(ctx context.Context, m *linkConditionModel) error {
	body := map[string]any{
		"enabled":   m.Enabled.ValueBool(),
		"iface":     m.Iface.ValueString(),
		"delay_ms":  m.DelayMs.ValueInt64(),
		"jitter_ms": m.JitterMs.ValueInt64(),
		"rate_kbps": m.RateKbps.ValueInt64(),
	}
	if !m.LossPct.IsNull() && !m.LossPct.IsUnknown() {
		body["loss_pct"] = m.LossPct.ValueFloat64()
	}
	_, err := r.client.DoJSON(ctx, "PUT", "/api/v2/sessions/"+url.PathEscape(m.SessionID.ValueString())+"/links/"+url.PathEscape(m.LinkID.ValueString())+"/condition", body)
	m.ID = types.StringValue(m.SessionID.ValueString() + ":" + m.LinkID.ValueString())
	return err
}
func (r *linkConditionResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m linkConditionModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.apply(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Apply link condition failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *linkConditionResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m linkConditionModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if _, err := r.client.DoJSON(ctx, "GET", "/api/v2/sessions/"+url.PathEscape(m.SessionID.ValueString())+"/links/"+url.PathEscape(m.LinkID.ValueString())+"/condition", nil); err != nil {
		resp.Diagnostics.AddError("Read link condition failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *linkConditionResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var m linkConditionModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.apply(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Update link condition failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *linkConditionResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var m linkConditionModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	_, _ = r.client.DoJSON(ctx, "PATCH", "/api/v2/sessions/"+url.PathEscape(m.SessionID.ValueString())+"/links/"+url.PathEscape(m.LinkID.ValueString())+"/condition", map[string]any{"enabled": false})
}

// --- pnetlab_staging ---
type stagingResource struct{ client *Client }
type stagingModel struct {
	ID       types.String `tfsdk:"id"`
	LabID    types.String `tfsdk:"lab_id"`
	PlanJSON types.String `tfsdk:"plan_json"`
}

func NewStagingResource() resource.Resource { return &stagingResource{} }
func (r *stagingResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_staging"
}
func (r *stagingResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Parallel DAG wave staging plan for a lab.",
		Attributes: map[string]schema.Attribute{
			"id":        schema.StringAttribute{Computed: true},
			"lab_id":    schema.StringAttribute{Required: true},
			"plan_json": schema.StringAttribute{Required: true},
		},
	}
}
func (r *stagingResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client, _ = getClient(req.ProviderData)
	}
}
func (r *stagingResource) put(ctx context.Context, m *stagingModel) error {
	var payload map[string]any
	if err := json.Unmarshal([]byte(m.PlanJSON.ValueString()), &payload); err != nil {
		return err
	}
	_, err := r.client.DoJSON(ctx, "PUT", "/api/v2/labs/"+url.PathEscape(m.LabID.ValueString())+"/staging", payload)
	m.ID = m.LabID
	return err
}
func (r *stagingResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m stagingModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.put(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Save staging failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *stagingResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m stagingModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if _, err := r.client.DoJSON(ctx, "GET", "/api/v2/labs/"+url.PathEscape(m.LabID.ValueString())+"/staging", nil); err != nil {
		resp.Diagnostics.AddError("Read staging failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *stagingResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var m stagingModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.put(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Update staging failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *stagingResource) Delete(_ context.Context, _ resource.DeleteRequest, _ *resource.DeleteResponse) {}

// --- pnetlab_wireless_model ---
type wirelessModelResource struct{ client *Client }
type wirelessRFModel struct {
	ID        types.String `tfsdk:"id"`
	SessionID types.String `tfsdk:"session_id"`
	ModelJSON types.String `tfsdk:"model_json"`
}

func NewWirelessModelResource() resource.Resource { return &wirelessModelResource{} }
func (r *wirelessModelResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_wireless_model"
}
func (r *wirelessModelResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Persisted per-lab Wireless 2.0 RF model.",
		Attributes: map[string]schema.Attribute{
			"id":         schema.StringAttribute{Computed: true},
			"session_id": schema.StringAttribute{Required: true},
			"model_json": schema.StringAttribute{Required: true},
		},
	}
}
func (r *wirelessModelResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client, _ = getClient(req.ProviderData)
	}
}
func (r *wirelessModelResource) put(ctx context.Context, m *wirelessRFModel) error {
	var payload map[string]any
	if err := json.Unmarshal([]byte(m.ModelJSON.ValueString()), &payload); err != nil {
		return err
	}
	_, err := r.client.DoJSON(ctx, "PUT", "/api/v2/wireless/path-loss-model/"+url.PathEscape(m.SessionID.ValueString()), payload)
	m.ID = m.SessionID
	return err
}
func (r *wirelessModelResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m wirelessRFModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.put(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Save wireless model failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *wirelessModelResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m wirelessRFModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if _, err := r.client.DoJSON(ctx, "GET", "/api/v2/wireless/path-loss-model/"+url.PathEscape(m.SessionID.ValueString()), nil); err != nil {
		resp.Diagnostics.AddError("Read wireless model failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *wirelessModelResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var m wirelessRFModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.put(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Update wireless model failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *wirelessModelResource) Delete(_ context.Context, _ resource.DeleteRequest, _ *resource.DeleteResponse) {}

// --- pnetlab_wireless_obstacle ---
type wirelessObstacleResource struct{ client *Client }
type wirelessObstacleModel struct {
	ID         types.String  `tfsdk:"id"`
	SessionID  types.String  `tfsdk:"session_id"`
	ObstacleID types.String  `tfsdk:"obstacle_id"`
	Kind       types.String  `tfsdk:"kind"`
	LossDB     types.Float64 `tfsdk:"loss_db"`
	X1         types.Float64 `tfsdk:"x1"`
	Y1         types.Float64 `tfsdk:"y1"`
	X2         types.Float64 `tfsdk:"x2"`
	Y2         types.Float64 `tfsdk:"y2"`
}

func NewWirelessObstacleResource() resource.Resource { return &wirelessObstacleResource{} }
func (r *wirelessObstacleResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_wireless_obstacle"
}
func (r *wirelessObstacleResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Manage a single RF attenuation wall segment inside a session wireless model.",
		Attributes: map[string]schema.Attribute{
			"id":          schema.StringAttribute{Computed: true},
			"session_id":  schema.StringAttribute{Required: true},
			"obstacle_id": schema.StringAttribute{Required: true},
			"kind":        schema.StringAttribute{Required: true},
			"loss_db":     schema.Float64Attribute{Required: true},
			"x1":          schema.Float64Attribute{Required: true},
			"y1":          schema.Float64Attribute{Required: true},
			"x2":          schema.Float64Attribute{Required: true},
			"y2":          schema.Float64Attribute{Required: true},
		},
	}
}
func (r *wirelessObstacleResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client, _ = getClient(req.ProviderData)
	}
}
func (r *wirelessObstacleResource) upsert(ctx context.Context, m *wirelessObstacleModel, remove bool) error {
	path := "/api/v2/wireless/path-loss-model/" + url.PathEscape(m.SessionID.ValueString())
	cur, err := r.client.DoJSON(ctx, "GET", path, nil)
	if err != nil {
		return err
	}
	model, _ := cur["data"].(map[string]any)
	if model == nil {
		model = map[string]any{}
	}
	rawObs, _ := model["obstacles"].([]any)
	kept := make([]any, 0, len(rawObs)+1)
	for _, it := range rawObs {
		if om, ok := it.(map[string]any); ok && om["id"] == m.ObstacleID.ValueString() {
			continue
		}
		kept = append(kept, it)
	}
	if !remove {
		kept = append(kept, map[string]any{
			"id": m.ObstacleID.ValueString(), "kind": m.Kind.ValueString(), "loss_db": m.LossDB.ValueFloat64(),
			"x1": m.X1.ValueFloat64(), "y1": m.Y1.ValueFloat64(), "x2": m.X2.ValueFloat64(), "y2": m.Y2.ValueFloat64(),
		})
	}
	model["obstacles"] = kept
	_, err = r.client.DoJSON(ctx, "PUT", path, model)
	m.ID = types.StringValue(m.SessionID.ValueString() + ":" + m.ObstacleID.ValueString())
	return err
}
func (r *wirelessObstacleResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m wirelessObstacleModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.upsert(ctx, &m, false); err != nil {
		resp.Diagnostics.AddError("Create obstacle failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *wirelessObstacleResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m wirelessObstacleModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *wirelessObstacleResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var m wirelessObstacleModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.upsert(ctx, &m, false); err != nil {
		resp.Diagnostics.AddError("Update obstacle failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *wirelessObstacleResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var m wirelessObstacleModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	_ = r.upsert(ctx, &m, true)
}

// --- pnetlab_token ---
type tokenResource struct{ client *Client }
type tokenModel struct {
	ID          types.String `tfsdk:"id"`
	Name        types.String `tfsdk:"name"`
	Preset      types.String `tfsdk:"preset"`
	ExpiresDays types.Int64  `tfsdk:"expires_days"`
	Token       types.String `tfsdk:"token"`
}

func NewTokenResource() resource.Resource { return &tokenResource{} }
func (r *tokenResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_token"
}
func (r *tokenResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Create and revoke a scoped PAT v2 (pnl_pat_*).",
		Attributes: map[string]schema.Attribute{
			"id":           schema.StringAttribute{Computed: true},
			"name":         schema.StringAttribute{Required: true},
			"preset":       schema.StringAttribute{Optional: true, Computed: true, Default: stringdefault.StaticString("read-only")},
			"expires_days": schema.Int64Attribute{Optional: true, Computed: true, Default: int64default.StaticInt64(90)},
			"token":        schema.StringAttribute{Computed: true, Sensitive: true},
		},
	}
}
func (r *tokenResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client, _ = getClient(req.ProviderData)
	}
}
func (r *tokenResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m tokenModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	out, err := r.client.DoJSON(ctx, "POST", "/api/v2/tokens", map[string]any{
		"name": m.Name.ValueString(), "preset": m.Preset.ValueString(), "expires_days": m.ExpiresDays.ValueInt64(),
	})
	if err != nil {
		resp.Diagnostics.AddError("Create token failed", err.Error())
		return
	}
	if d, ok := out["data"].(map[string]any); ok {
		if tok, ok := d["token"].(string); ok {
			m.Token = types.StringValue(tok)
		}
		if item, ok := d["item"].(map[string]any); ok {
			if id, ok := item["id"].(string); ok {
				m.ID = types.StringValue(id)
			}
		}
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *tokenResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m tokenModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *tokenResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	resp.Diagnostics.AddError("Immutable token", "Replace pnetlab_token instead of updating in place.")
}
func (r *tokenResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var m tokenModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	_, _ = r.client.DoJSON(ctx, "DELETE", "/api/v2/tokens/"+url.PathEscape(m.ID.ValueString()), nil)
}

// --- pnetlab_webhook ---
type webhookResource struct{ client *Client }
type webhookModel struct {
	ID     types.String `tfsdk:"id"`
	URL    types.String `tfsdk:"url"`
	Secret types.String `tfsdk:"secret"`
	Events types.List   `tfsdk:"events"`
}

func NewWebhookResource() resource.Resource { return &webhookResource{} }
func (r *webhookResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_webhook"
}
func (r *webhookResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "HMAC-SHA256 signed webhook subscription.",
		Attributes: map[string]schema.Attribute{
			"id":     schema.StringAttribute{Computed: true},
			"url":    schema.StringAttribute{Required: true},
			"secret": schema.StringAttribute{Required: true, Sensitive: true},
			"events": schema.ListAttribute{ElementType: types.StringType, Required: true},
		},
	}
}
func (r *webhookResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client, _ = getClient(req.ProviderData)
	}
}
func (r *webhookResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m webhookModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	var evs []string
	resp.Diagnostics.Append(m.Events.ElementsAs(ctx, &evs, false)...)
	if resp.Diagnostics.HasError() {
		return
	}
	out, err := r.client.DoJSON(ctx, "POST", "/api/v2/webhooks", map[string]any{
		"url": m.URL.ValueString(), "secret": m.Secret.ValueString(), "events": evs,
	})
	if err != nil {
		resp.Diagnostics.AddError("Create webhook failed", err.Error())
		return
	}
	if d, ok := out["data"].(map[string]any); ok {
		if id, ok := d["id"].(string); ok {
			m.ID = types.StringValue(id)
		}
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *webhookResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m webhookModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *webhookResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	resp.Diagnostics.AddError("Immutable webhook", "Replace pnetlab_webhook instead of updating in place.")
}
func (r *webhookResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var m webhookModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	_, _ = r.client.DoJSON(ctx, "DELETE", "/api/v2/webhooks/"+url.PathEscape(m.ID.ValueString()), nil)
}

// --- pnetlab_truth_poller ---
type truthPollerResource struct{ client *Client }
type truthPollerModel struct {
	ID        types.String `tfsdk:"id"`
	SessionID types.String `tfsdk:"session_id"`
	NodeID    types.String `tfsdk:"node_id"`
	Role      types.String `tfsdk:"role"`
	Ifc       types.String `tfsdk:"ifc"`
	Target    types.String `tfsdk:"target"`
	IntervalS types.Int64  `tfsdk:"interval_s"`
	Enabled   types.Bool   `tfsdk:"enabled"`
}

func NewTruthPollerResource() resource.Resource { return &truthPollerResource{} }
func (r *truthPollerResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_truth_poller"
}
func (r *truthPollerResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Configure background guest 802.11 truth auto-polling for a wireless node.",
		Attributes: map[string]schema.Attribute{
			"id":         schema.StringAttribute{Computed: true},
			"session_id": schema.StringAttribute{Required: true},
			"node_id":    schema.StringAttribute{Required: true},
			"role":       schema.StringAttribute{Optional: true, Computed: true, Default: stringdefault.StaticString("sta")},
			"ifc":        schema.StringAttribute{Optional: true, Computed: true, Default: stringdefault.StaticString("wlan0")},
			"target":     schema.StringAttribute{Optional: true},
			"interval_s": schema.Int64Attribute{Optional: true, Computed: true, Default: int64default.StaticInt64(30)},
			"enabled":    schema.BoolAttribute{Optional: true, Computed: true, Default: booldefault.StaticBool(true)},
		},
	}
}
func (r *truthPollerResource) Configure(_ context.Context, req resource.ConfigureRequest, _ *resource.ConfigureResponse) {
	if req.ProviderData != nil {
		r.client, _ = getClient(req.ProviderData)
	}
}
func (r *truthPollerResource) put(ctx context.Context, m *truthPollerModel) error {
	body := map[string]any{
		"node_id":    m.NodeID.ValueString(),
		"role":       m.Role.ValueString(),
		"ifc":        m.Ifc.ValueString(),
		"interval_s": m.IntervalS.ValueInt64(),
		"enabled":    m.Enabled.ValueBool(),
	}
	if !m.Target.IsNull() && m.Target.ValueString() != "" {
		body["target"] = m.Target.ValueString()
	}
	_, err := r.client.DoJSON(ctx, "PUT", "/api/v2/wireless/truth/"+url.PathEscape(m.SessionID.ValueString())+"/poller", body)
	m.ID = types.StringValue(m.SessionID.ValueString() + ":" + m.NodeID.ValueString())
	return err
}
func (r *truthPollerResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var m truthPollerModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.put(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Configure truth poller failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *truthPollerResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var m truthPollerModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if _, err := r.client.DoJSON(ctx, "GET", "/api/v2/wireless/truth/"+url.PathEscape(m.SessionID.ValueString())+"/poller", nil); err != nil {
		resp.Diagnostics.AddError("Read truth poller failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *truthPollerResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var m truthPollerModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	if err := r.put(ctx, &m); err != nil {
		resp.Diagnostics.AddError("Update truth poller failed", err.Error())
		return
	}
	resp.Diagnostics.Append(resp.State.Set(ctx, &m)...)
}
func (r *truthPollerResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var m truthPollerModel
	resp.Diagnostics.Append(req.State.Get(ctx, &m)...)
	if resp.Diagnostics.HasError() {
		return
	}
	_, _ = r.client.DoJSON(ctx, "PUT", "/api/v2/wireless/truth/"+url.PathEscape(m.SessionID.ValueString())+"/poller", map[string]any{
		"node_id": m.NodeID.ValueString(), "enabled": false,
	})
}

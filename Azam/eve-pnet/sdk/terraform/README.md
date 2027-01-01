# terraform-provider-pnetlab (Terraform & OpenTofu)

Full HashiCorp `terraform-plugin-framework` provider for PNetLab `2.1.4-8.4.7`, backed by `/api/v2/*`.
Supports 8 resources (`pnetlab_lab`, `pnetlab_link_condition`, `pnetlab_staging`,
`pnetlab_wireless_model`, `pnetlab_wireless_obstacle`, `pnetlab_truth_poller`, `pnetlab_token`, `pnetlab_webhook`)
and 5 data sources (`pnetlab_lab_size`, `pnetlab_layer3_addresses`, `pnetlab_testbed`,
`pnetlab_wireless_links`, `pnetlab_wireless_heatmap`).

Run `go build .` to produce the provider binary (`registry.terraform.io/pnetlab/pnetlab`),
or `./terraform-provider-pnetlab -schema` to inspect the JSON contract.
Environment fallbacks: `PNETLAB_URL`, `PNETLAB_TOKEN`, `PNETLAB_INSECURE`.

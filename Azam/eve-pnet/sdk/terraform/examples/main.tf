terraform {
  required_providers {
    pnetlab = {
      source  = "registry.terraform.io/pnetlab/pnetlab"
      version = "2.1.4-8.4.7"
    }
  }
}

variable "pnetlab_url" {
  type = string
}

variable "pnetlab_token" {
  type      = string
  sensitive = true
}

provider "pnetlab" {
  address  = var.pnetlab_url
  token    = var.pnetlab_token # Scoped PAT v2 (preset: netdevops)
  insecure = true
}

data "pnetlab_lab_size" "campus" {
  spec   = file("${path.module}/topology.pnet.yml")
  format = "pnet-yaml"
}

resource "pnetlab_wireless_model" "office" {
  session_id = "1"
  model_json = jsonencode({
    band              = "6"
    channel_width_mhz = 80
    psc_only          = true
    path_loss_exp_n   = 3.0
  })
}

output "ksm_estimated_ram_mb" {
  value = jsondecode(data.pnetlab_lab_size.campus.result_json)["estimated_rss_mb"]
}

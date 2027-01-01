terraform {
  required_providers {
    pnetlab = {
      source  = "registry.local/pnetlab/pnetlab"
      version = "2.0.0"
    }
  }
}

provider "pnetlab" {
  address     = var.pnetlab_url
  token       = var.pnetlab_token # Scoped PAT v2 (preset: netdevops)
  skip_verify = true
}

data "pnetlab_lab_size" "campus" {
  spec   = file("${path.module}/topology.pnet.yml")
  format = "pnet-yaml"
}

resource "pnetlab_wireless_model" "office" {
  session_id        = "1"
  band              = "6"
  channel_width_mhz = 80
  psc_only          = true
  path_loss_exp_n   = 3.0
}

output "ksm_estimated_ram_mb" {
  value = data.pnetlab_lab_size.campus.ksm_estimated_ram_mb
}

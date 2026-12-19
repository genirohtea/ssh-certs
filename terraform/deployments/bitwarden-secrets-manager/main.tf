##### Key Creation

resource "time_rotating" "key_rotation_interval" {
  rotation_years = 1
}

resource "time_static" "rotate" {
  # Changes when the key is rotated
  rfc3339 = time_rotating.key_rotation_interval.id
}

resource "tls_private_key" "userca-key" {
  algorithm   = var.key_type
  ecdsa_curve = var.key_type == "ECDSA" ? var.ecdsa_curve : null
  rsa_bits    = var.key_type == "RSA" ? var.rsa_bits : null
  lifecycle {
    replace_triggered_by = [
      time_static.rotate
    ]
  }
}

resource "tls_private_key" "hostca-key" {
  algorithm   = var.key_type
  ecdsa_curve = var.key_type == "ECDSA" ? var.ecdsa_curve : null
  rsa_bits    = var.key_type == "RSA" ? var.rsa_bits : null
  lifecycle {
    replace_triggered_by = [
      time_static.rotate
    ]
  }
}

locals {
  key_comps = [
    { field_name = "private_key_openssh", field_key = "priopenssh" },
    { field_name = "private_key_pem", field_key = "pripem" },
    { field_name = "private_key_pem_pkcs8", field_key = "pripkcs8" },
    { field_name = "public_key_fingerprint_md5", field_key = "md5" },
    { field_name = "public_key_fingerprint_sha256", field_key = "sha256" },
    { field_name = "public_key_openssh", field_key = "pubopenssh" },
    { field_name = "public_key_pem", field_key = "pubpem" },
  ]

  # Composite OpenSSH PQC keys only exist in OpenSSH format (no legacy PEM/PKCS#8).
  pqc_key_comps = [
    { field_name = "private_key_openssh", field_key = "priopenssh" },
    { field_name = "public_key_fingerprint_md5", field_key = "md5" },
    { field_name = "public_key_fingerprint_sha256", field_key = "sha256" },
    { field_name = "public_key_openssh", field_key = "pubopenssh" },
  ]

  userca_key_name     = "kvk-${var.service}-${terraform.workspace}-${var.site}-userca"
  hostca_key_name     = "kvk-${var.service}-${terraform.workspace}-${var.site}-hostca"
  pqc_userca_key_name = "kvk-${var.service}-${terraform.workspace}-${var.site}-pqc-userca"
  pqc_hostca_key_name = "kvk-${var.service}-${terraform.workspace}-${var.site}-pqc-hostca"
}

##### PQC Key Creation (Phase 2 — OpenSSH >= 10.6 composite ML-DSA CAs)
# hashicorp/tls does not support OpenSSH composite PQC keys, so we generate them
# via ssh-keygen and persist the output in encrypted OpenTofu state via
# terraform_data, rotating only when time_static.rotate or var.pqc_key_type changes.

data "external" "pqc_userca_key" {
  count   = var.enable_pqc_ca ? 1 : 0
  program = ["${path.module}/scripts/generate_pqc_ssh_key.sh", var.pqc_key_type, local.pqc_userca_key_name]
}

resource "terraform_data" "pqc_userca_key" {
  count            = var.enable_pqc_ca ? 1 : 0
  input            = sensitive(data.external.pqc_userca_key[0].result)
  triggers_replace = [time_static.rotate.id, var.pqc_key_type]

  lifecycle {
    ignore_changes = [input]
  }
}

data "external" "pqc_hostca_key" {
  count   = var.enable_pqc_ca ? 1 : 0
  program = ["${path.module}/scripts/generate_pqc_ssh_key.sh", var.pqc_key_type, local.pqc_hostca_key_name]
}

resource "terraform_data" "pqc_hostca_key" {
  count            = var.enable_pqc_ca ? 1 : 0
  input            = sensitive(data.external.pqc_hostca_key[0].result)
  triggers_replace = [time_static.rotate.id, var.pqc_key_type]

  lifecycle {
    ignore_changes = [input]
  }
}

##### Project Finding

data "bitwarden-secrets_projects" "all_projects" {
}

locals {
  matching_projects = [
    for project in data.bitwarden-secrets_projects.all_projects.projects : project
    if project.name == var.site
  ]

  # If you are getting deadbeef, you must have the following setup:
  #   1. A BWS project with name == var.site
  #   2. Your BWS access token must have R/W permissions to that project
  project_id = length(local.matching_projects) == 1 ? local.matching_projects[0].id : "0xdeadbeef"
}

##### Storing the secret

resource "time_sleep" "wait_3_seconds" {
  create_duration = "3s"
}

resource "bitwarden-secrets_secret" "userca-key" {
  count = length(local.key_comps)

  key = format("%s-%s", local.userca_key_name, local.key_comps[count.index]["field_key"])

  value = tls_private_key.userca-key[local.key_comps[count.index]["field_name"]]

  note = jsonencode({
    content_type    = local.key_comps[count.index]["field_name"]
    expiration_date = timeadd(time_rotating.key_rotation_interval.rotation_rfc3339, "8760h") # 1 Year buffer on key expiration
    environment     = terraform.workspace
    service         = var.service
    site            = var.site
  })

  project_id = local.project_id

  # BWS rate limits aggressively, -parallelism 1 is required
  depends_on = [time_sleep.wait_3_seconds]
}

resource "bitwarden-secrets_secret" "hostca-key" {
  count = length(local.key_comps)

  key = format("%s-%s", local.hostca_key_name, local.key_comps[count.index]["field_key"])

  value = tls_private_key.hostca-key[local.key_comps[count.index]["field_name"]]

  note = jsonencode({
    content_type    = local.key_comps[count.index]["field_name"]
    expiration_date = timeadd(time_rotating.key_rotation_interval.rotation_rfc3339, "8760h") # 1 Year buffer on key expiration
    environment     = terraform.workspace
    service         = var.service
    site            = var.site
  })

  project_id = local.project_id

  # BWS rate limits aggressively, -parallelism 1 is required
  depends_on = [time_sleep.wait_3_seconds]
}

resource "bitwarden-secrets_secret" "pqc-userca-key" {
  count = var.enable_pqc_ca ? length(local.pqc_key_comps) : 0

  key = format("%s-%s", local.pqc_userca_key_name, local.pqc_key_comps[count.index]["field_key"])

  value = sensitive(terraform_data.pqc_userca_key[0].output[local.pqc_key_comps[count.index]["field_name"]])

  note = jsonencode({
    content_type    = local.pqc_key_comps[count.index]["field_name"]
    key_type        = var.pqc_key_type
    expiration_date = timeadd(time_rotating.key_rotation_interval.rotation_rfc3339, "8760h") # 1 Year buffer on key expiration
    environment     = terraform.workspace
    service         = var.service
    site            = var.site
  })

  project_id = local.project_id

  # BWS rate limits aggressively, -parallelism 1 is required
  depends_on = [time_sleep.wait_3_seconds]
}

resource "bitwarden-secrets_secret" "pqc-hostca-key" {
  count = var.enable_pqc_ca ? length(local.pqc_key_comps) : 0

  key = format("%s-%s", local.pqc_hostca_key_name, local.pqc_key_comps[count.index]["field_key"])

  value = sensitive(terraform_data.pqc_hostca_key[0].output[local.pqc_key_comps[count.index]["field_name"]])

  note = jsonencode({
    content_type    = local.pqc_key_comps[count.index]["field_name"]
    key_type        = var.pqc_key_type
    expiration_date = timeadd(time_rotating.key_rotation_interval.rotation_rfc3339, "8760h") # 1 Year buffer on key expiration
    environment     = terraform.workspace
    service         = var.service
    site            = var.site
  })

  project_id = local.project_id

  # BWS rate limits aggressively, -parallelism 1 is required
  depends_on = [time_sleep.wait_3_seconds]
}

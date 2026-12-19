
variable "state_passphrase" {
  type        = string
  description = "The passphrase to encrypt the state with"
  sensitive   = true
}

######

variable "service" {
  type        = string
  description = "The name of the service"
  default     = "sshcerts"
}

variable "site" {
  type        = string
  description = "The name of the site"
  default     = "klaus"
}


########

variable "access_token" {
  type        = string
  description = "The access token to use for authentication."
  default     = null
}

variable "organization_id" {
  type        = string
  description = "The Bitwarden organization ID that owns the secrets."
  default     = null
}

variable "api_url" {
  type        = string
  description = "Bitwarden Secrets Manager API endpoint. Use https://api.bitwarden.eu for EU cloud or your self-hosted URL."
  default     = "https://api.bitwarden.com"
}

variable "identity_url" {
  type        = string
  description = "Bitwarden Identity endpoint. Use https://identity.bitwarden.eu for EU cloud or your self-hosted URL."
  default     = "https://identity.bitwarden.com"
}


########

variable "key_type" {
  description = "The key type"
  default     = "ED25519"
  type        = string
  validation {
    condition     = contains(["ECDSA", "RSA", "ED25519"], var.key_type)
    error_message = "The key_type must be one of the following: ECDSA, RSA, ED25519"
  }
}

variable "ecdsa_curve" {
  description = "Elliptic curve used when key_type is ECDSA (P384 recommended as classical fallback)"
  default     = "P384"
  type        = string
  validation {
    condition     = contains(["P256", "P384", "P521"], var.ecdsa_curve)
    error_message = "The ecdsa_curve must be one of the following: P256, P384, P521"
  }
}

variable "rsa_bits" {
  description = "Key size in bits when key_type is RSA (minimum 3072)"
  default     = 4096
  type        = number
  validation {
    condition     = var.rsa_bits >= 3072
    error_message = "The rsa_bits must be at least 3072"
  }
}

variable "enable_pqc_ca" {
  description = "Provision parallel composite post-quantum User and Host CAs via OpenSSH >= 10.6 ssh-keygen"
  default     = false
  type        = bool
}

variable "pqc_key_type" {
  description = "Composite post-quantum OpenSSH key type for PQC CAs (mldsa44-ed25519 in OpenSSH 10.6+; mldsa87-p384 once released)"
  default     = "mldsa44-ed25519"
  type        = string
  validation {
    condition     = contains(["mldsa44-ed25519", "mldsa87-p384"], var.pqc_key_type)
    error_message = "The pqc_key_type must be one of the following: mldsa44-ed25519, mldsa87-p384"
  }
}

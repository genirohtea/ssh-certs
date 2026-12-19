# Bitwarden Secrets Manager

## Required Pre-req

### Local Machine

Edit `terraform.tfvars` to include `state_passphrase = "<state_password>"`, then:

```sh
tofu init
tofu workspace new prod
tofu plan
tofu apply
```

## Using

```sh
terraform init -backend-config klaus_curie_dev_backend.hcl -upgrade
terraform workspace new dev
```

## Post-Quantum CA (Phase 2)

To provision parallel composite post-quantum User and Host CAs (`mldsa44-ed25519`, or `mldsa87-p384` once released in OpenSSH) alongside the classical CA, install OpenSSH >= 10.6 on the machine running OpenTofu
and set in `terraform.tfvars`:

```hcl
enable_pqc_ca = true
pqc_key_type  = "mldsa44-ed25519"
```

After `tofu apply`, copy the PQC secret IDs into your Ansible playbook's `pqc_ca_bws_secret_ids:` map:

```sh
tofu output -raw ansible_pqc_bws_secret_ids
```

References:

- <https://stackoverflow.com/questions/72331158/terraform-different-backend-for-each-project>
- <https://www.reddit.com/r/Terraform/comments/1bgzgm1/terraform_workspace_and_repositories_set_up/>
- <https://github.com/terraform-google-modules/terraform-example-foundation/blob/master/0-bootstrap/main.tf>

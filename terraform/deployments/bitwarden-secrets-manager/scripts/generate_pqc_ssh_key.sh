#!/usr/bin/env bash
# Generates a composite post-quantum OpenSSH keypair via OpenSSH >= 10.6
# ssh-keygen and returns a flat JSON map compatible with the Terraform/OpenTofu
# `hashicorp/external` data source.
set -euo pipefail
umask 077

# Drain JSON query passed on stdin by hashicorp/external to avoid SIGPIPE.
if [[ ! -t 0 ]]; then
  cat >/dev/null
fi

key_type="${1:-mldsa44-ed25519}"
comment="${2:-ssh-certs-pqc-ca}"
expected_alg="ssh-${key_type}"

if ! command -v ssh >/dev/null 2>&1 || ! command -v ssh-keygen >/dev/null 2>&1; then
  echo "ERROR: OpenSSH (ssh and ssh-keygen) >= 10.6 is required to generate PQC CA keys." >&2
  exit 1
fi

if ! ssh -Q key 2>/dev/null | grep -qx "${expected_alg}"; then
  echo "ERROR: Installed OpenSSH does not support '${expected_alg}' (found: $(ssh -V 2>&1))." >&2
  echo "Upgrade OpenSSH to >= 10.6p2 (10.4/10.5 experimental @openssh.com names are incompatible)." >&2
  exit 1
fi

tmp_dir=$(mktemp -d)
cleanup() {
  rm -rf "${tmp_dir}"
}
trap cleanup EXIT

key_file="${tmp_dir}/ca_key"
ssh-keygen -q -t "${key_type}" -N "" -C "${comment}" -f "${key_file}"

sha256_fp=$(ssh-keygen -lf "${key_file}.pub" -E sha256 | awk '{print $2}')
md5_fp=$(ssh-keygen -lf "${key_file}.pub" -E md5 | awk '{print $2}')

python3 - "${key_file}" "${key_file}.pub" "${sha256_fp}" "${md5_fp}" <<'PY'
import json
import pathlib
import sys

priv_path, pub_path, sha256_fp, md5_fp = sys.argv[1:5]
print(
    json.dumps(
        {
            "private_key_openssh": pathlib.Path(priv_path).read_text(encoding="utf-8"),
            "public_key_openssh": pathlib.Path(pub_path).read_text(encoding="utf-8"),
            "public_key_fingerprint_sha256": sha256_fp,
            "public_key_fingerprint_md5": md5_fp,
        },
    ),
)
PY

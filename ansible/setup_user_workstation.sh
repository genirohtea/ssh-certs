#!/usr/bin/env bash
# https://betterdev.blog/minimal-safe-bash-script-template/
set -Eeuxo pipefail

# script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" &>/dev/null && pwd -P)

upsearch() {
  slashes=${PWD//[^\/]/}
  directory="$PWD"
  for ((n = ${#slashes}; n > 0; --n)); do
    test -e "$directory/$1" && break
    directory="$directory/.."
  done
  ansible_dir=$(python3 -c "import os;print(os.path.abspath('${directory}'))")
  echo "${ansible_dir}"
}

ansible_dir=$(upsearch ".ansible_root_signpost")
echo "Identified ansible root directory as ${ansible_dir}"

usage() {
  cat <<EOF
Usage: $(basename "${BASH_SOURCE[0]}") [-h] [-v] [-t <tags>] [-r] [-i] [-s <SHA>] -H <host>

This script runs the Ansible playbook for signing a host server for ssh certificates.

Example: ./setup_user_workstation.sh --host localhost --site sitename --env prod --user username --domain "*example.com" --add_root

Available options:

-h, --help      Print this help and exit
-v, --verbose   Print script debug info
-t, --tags      Specify Ansible tags to run specific tasks
-H, --host      Specify the host from the Ansible inventory to run the playbook on
-s, --site      The site the workstation will connect to
-e, --env       The environment in the site to connect to
-u, --user      The user that will be used to connect to the servers
-d, --domain    The host domain regex that will be connected to
-E, --expiry      The expiry timeframe of the generated certificate
-S, --use_ssh_pass Use password based ssh authentication
-p, --principals  The principals to sign the certificate for (in addition to the user)
-r, --add_root    Adds root to the principals
-k, --user_key_source  Source of the user SSH key to sign: "agent" (default — pull
                  from the running ssh-agent, matched by comment "<user>-<env>-<site>")
                  or "generate" (create an Ed25519 keypair on disk)
--default_ssh_user Override default User in the primary Host <domain> stanza (role default: root)
--host_user       Repeatable per-host User override emitted before Host <domain>, in the form
                  "<host_pattern>[,<host_pattern>...]=<user>" (prepended ahead of
                  vars/workstation_*.yml so CLI entries win on overlapping hosts while preserving
                  remaining site defaults)
EOF
  exit
}

die() {
  local msg=$1
  local code=${2-1} # default exit status 1
  msg "$msg"
  exit "$code"
}

require_option_value() {
  local opt="$1"
  if [[ $# -lt 2 || -z "${2-}" || "${2-}" == -* ]]; then
    die "Option ${opt} requires a value"
  fi
}

matches_ascii_regex() {
  local LC_ALL=C
  [[ "$1" =~ $2 ]]
}

tags=''
add_root='false'
use_ssh_pass='false'
user_key_source='agent'
default_ssh_user=''
has_default_ssh_user='false'
host_user_overrides=()
parse_params() {
  while :; do
    case "${1-}" in
      -h | --help) usage ;;
      -v | --verbose)
        set -x
        verbosity="-vvv"
        ;;
      -t | --tags)
        require_option_value "${@:1:2}"
        tags="${2-}"
        shift
        ;;
      -H | --host)
        require_option_value "${@:1:2}"
        host="${2-}"
        shift
        ;;
      -s | --site)
        require_option_value "${@:1:2}"
        site="${2-}"
        shift
        ;;
      -e | --env)
        require_option_value "${@:1:2}"
        env="${2-}"
        shift
        ;;
      -u | --user)
        require_option_value "${@:1:2}"
        user="${2-}"
        shift
        ;;
      -d | --domain)
        require_option_value "${@:1:2}"
        domain="${2-}"
        shift
        ;;
      -E | --expiry)
        require_option_value "${@:1:2}"
        expiry="${2-}"
        shift
        ;;
      -p | --principals)
        require_option_value "${@:1:2}"
        extra_principals="${2-}"
        shift
        ;;
      -r | --add_root) add_root='true' ;;         # example flag
      -S | --use_ssh_pass) use_ssh_pass='true' ;; # example flag
      -k | --user_key_source)
        require_option_value "${@:1:2}"
        user_key_source="${2-}"
        shift
        ;;
      --default_ssh_user)
        require_option_value "${@:1:2}"
        has_default_ssh_user='true'
        default_ssh_user="${2-}"
        shift
        ;;
      --host_user)
        require_option_value "${@:1:2}"
        host_user_overrides+=("${2-}")
        shift
        ;;
      -?*) die "Unknown option: $1" ;;
      *) break ;;
    esac
    shift
  done

  [[ $# -eq 0 ]] || die "Unexpected argument(s): $*"
  args=("$@")

  # check required params and arguments
  [[ -z "${host-}" ]] && die "Missing required parameter: host"
  [[ -z "${site-}" ]] && die "Missing required parameter: site"
  [[ -z "${env-}" ]] && die "Missing required parameter: env"
  [[ -z "${user-}" ]] && die "Missing required parameter: user"
  [[ -z "${domain-}" ]] && die "Missing required parameter: domain"
  [[ -z "${use_ssh_pass-}" ]] && die "Missing required parameter: use_ssh_pass"
  if [[ -z "${expiry-}" ]]; then
    expiry="+395d"
  fi
  if [[ -z "${extra_principals-}" ]]; then
    principals="${user}"
  else
    principals="${extra_principals},${user}"
  fi

  if [[ "${add_root}" == "true" ]]; then
    principals="${principals},root"
  fi

  if [[ "${user_key_source}" != "agent" && "${user_key_source}" != "generate" ]]; then
    die "Invalid --user_key_source: ${user_key_source} (must be 'agent' or 'generate')"
  fi

  local username_re='^[A-Za-z0-9_][A-Za-z0-9._-]*$'
  local host_pattern_re='^!?[A-Za-z0-9._*?:][A-Za-z0-9._*?:-]*$'

  if [[ "${has_default_ssh_user}" == "true" ]]; then
    if [[ "${default_ssh_user}" == *$'\n'* || "${default_ssh_user}" == *$'\r'* ]]; then
      die "Invalid --default_ssh_user value (newlines are not allowed)"
    fi
    if [[ -z "${default_ssh_user}" ]] || ! matches_ascii_regex "${default_ssh_user}" "${username_re}"; then
      die "Invalid --default_ssh_user: '${default_ssh_user}'"
    fi
  fi

  for spec in "${host_user_overrides[@]+"${host_user_overrides[@]}"}"; do
    if [[ "${spec}" == *$'\n'* || "${spec}" == *$'\r'* ]]; then
      die "Invalid --host_user value (newlines are not allowed)"
    fi
    if [[ "${spec}" != *=* ]]; then
      die "Invalid --host_user '${spec}' (expected '<host_pattern>[,<host_pattern>...]=<user>')"
    fi
    local hosts_csv="${spec%%=*}"
    local override_user="${spec#*=}"
    if [[ -z "${hosts_csv}" || -z "${override_user}" ]] || ! matches_ascii_regex "${override_user}" "${username_re}"; then
      die "Invalid --host_user '${spec}' (expected non-empty host pattern(s) and valid username)"
    fi
    if [[ "${hosts_csv}" == *, || "${hosts_csv}" == ,* || "${hosts_csv}" == *,,* ]]; then
      die "Invalid --host_user '${spec}' (empty host pattern)"
    fi
    local remaining="${hosts_csv}"
    local token=""
    local positive_count=0
    while :; do
      if [[ "${remaining}" == *,* ]]; then
        token="${remaining%%,*}"
        remaining="${remaining#*,}"
      else
        token="${remaining}"
        remaining=""
      fi
      if [[ -z "${token}" || "${token}" == "*" || "${token}" == "!*" ]] ||
        ! matches_ascii_regex "${token}" "${host_pattern_re}"; then
        die "Invalid host pattern '${token}' in --host_user '${spec}'"
      fi
      if [[ "${token}" != !* ]]; then
        positive_count=$((positive_count + 1))
      fi
      [[ -z "${remaining}" ]] && break
    done
    if [[ ${positive_count} -eq 0 ]]; then
      die "Invalid --host_user '${spec}' (at least one non-negated host pattern is required)"
    fi
  done

  return 0
}

msg() {
  echo >&2 -e "${1-}"
}

parse_params "$@"

msg "Read parameters:"
msg "- arguments: ${args[*]-}"
msg "- environment: ${env-}"
msg "- host: ${host-}"
msg "- site: ${site-}"
msg "- user: ${user-}"
msg "- domain: ${domain-}"
msg "- expiry: ${expiry-}"
msg "- principals: ${principals-}"
msg "- user_key_source: ${user_key_source-}"
if [[ -n "${default_ssh_user}" ]]; then
  msg "- default_ssh_user: ${default_ssh_user}"
fi
if [[ ${#host_user_overrides[@]} -gt 0 ]]; then
  msg "- host_user overrides (prepended to site defaults): ${host_user_overrides[*]}"
fi

read -p "Please confirm arguments: " -n 1 -r
echo # move to a new line
if [[ $REPLY =~ ^[Yy]$ ]]; then
  msg "User accepted arguments"
else
  die "User rejected arguments"
fi

msg "Running playbook on ${host}"

if [[ -n "${tags-}" ]]; then
  tags="--tags ${tags}"
fi

localhost_args=""
if [ "$host" == "localhost" ]; then
  localhost_args="--connection=local"
  echo "localhost_args is set to $localhost_args"
else
  echo "host is not localhost, no action taken."
fi

if [[ "${use_ssh_pass}" == "true" ]]; then
  ssh_pass="--ask-pass"
fi

pushd "${ansible_dir}"

extra_vars_json=$(
  EXTRA_SITE="${site}" \
    EXTRA_ENV="${env}" \
    EXTRA_USER="${user}" \
    EXTRA_EXPIRY="${expiry}" \
    EXTRA_PRINCIPALS="${principals}" \
    EXTRA_DOMAIN="${domain}" \
    EXTRA_USER_KEY_SOURCE="${user_key_source}" \
    EXTRA_DEFAULT_SSH_USER="${default_ssh_user}" \
    python3 -c '
import json, os, re, sys

USER_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*", re.ASCII)
HOST_RE = re.compile(r"!?[A-Za-z0-9._*?:][A-Za-z0-9._*?:-]*", re.ASCII)

data = {
    "site": os.environ["EXTRA_SITE"],
    "env": os.environ["EXTRA_ENV"],
    "user": os.environ["EXTRA_USER"],
    "expiry": os.environ["EXTRA_EXPIRY"],
    "principals": os.environ["EXTRA_PRINCIPALS"],
    "domain": os.environ["EXTRA_DOMAIN"],
    "user_key_source": os.environ["EXTRA_USER_KEY_SOURCE"],
}
default_ssh_user = os.environ["EXTRA_DEFAULT_SSH_USER"]
if default_ssh_user:
    if "\n" in default_ssh_user or "\r" in default_ssh_user or not USER_RE.fullmatch(default_ssh_user):
        raise SystemExit(f"Invalid --default_ssh_user: {default_ssh_user!r}")
    data["ssh_config_default_user"] = default_ssh_user
if len(sys.argv) > 1:
    overrides = []
    for spec in sys.argv[1:]:
        if "\n" in spec or "\r" in spec or "=" not in spec:
            raise SystemExit(f"Invalid --host_user: {spec!r}")
        hosts_csv, override_user = spec.split("=", 1)
        if not hosts_csv or not USER_RE.fullmatch(override_user):
            raise SystemExit(f"Invalid --host_user: {spec!r}")
        hosts = hosts_csv.split(",")
        if any(not h or h in ("*", "!*") or not HOST_RE.fullmatch(h) for h in hosts):
            raise SystemExit(f"Invalid host pattern in --host_user: {spec!r}")
        if not any(not h.startswith("!") for h in hosts):
            raise SystemExit(f"At least one non-negated host pattern is required in --host_user: {spec!r}")
        overrides.append({"hosts": hosts, "user": override_user})
    data["cli_ssh_config_host_overrides"] = overrides
print(json.dumps(data))
' "${host_user_overrides[@]+"${host_user_overrides[@]}"}"
)

# Turn on verbosity to see the ansible run command
set -x

# shellcheck disable=SC2086
ansible-playbook setup_user_workstation.yml ${ssh_pass:-} ${verbosity:-} ${tags} --extra-vars "${extra_vars_json}" -i "${host}", ${localhost_args}

# Turn off verbosity
set -x

popd

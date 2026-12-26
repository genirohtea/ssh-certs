"""Tests for workstation playbook, prod/klaus overrides, and wrapper script."""

from __future__ import annotations

import importlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
ANSIBLE_DIR = REPO_ROOT / "ansible"
PLAYBOOK = ANSIBLE_DIR / "setup_user_workstation.yml"
SCRIPT = ANSIBLE_DIR / "setup_user_workstation.sh"
KLAUS_VARS = ANSIBLE_DIR / "vars" / "workstation_prod_klaus.yml"
ROLE_SUBMODULE_DIR = ANSIBLE_DIR / "roles" / "ssh_certificates"
ROLE_DEFAULTS = ROLE_SUBMODULE_DIR / "defaults" / "main.yml"
ROLE_TASKS_MAIN = ROLE_SUBMODULE_DIR / "tasks" / "main.yml"


def _strip_yaml_comments(text: str) -> str:
    """Remove full-line YAML comments so commented directives never satisfy assertions."""
    return "\n".join(line for line in text.splitlines() if not re.match(r"^\s*#", line))


def _load_yaml_optional(path: Path) -> Any | None:
    """Parse YAML structurally when PyYAML is available in the environment."""
    try:
        yaml_mod = importlib.import_module("yaml")
    except ModuleNotFoundError:
        return None
    return yaml_mod.safe_load(path.read_text(encoding="utf-8"))


def _find_task_index(tasks: list[dict[str, Any]], key: str) -> int:
    for idx, task in enumerate(tasks):
        if key in task:
            return idx
    raise AssertionError(f"Expected task containing {key!r}")


class SetupUserWorkstationTest(unittest.TestCase):
    """Verify workstation override wiring and wrapper script extra-vars handling."""

    def test_klaus_workstation_vars_configure_nixos_hosts_for_geniroh(self) -> None:
        expected_overrides = [
            {
                "hosts": [
                    "nas-prod-0.internal.klaus.geniroh.com",
                    "frigate.internal.klaus.geniroh.com",
                    "frigate-prod-0.internal.klaus.geniroh.com",
                ],
                "user": "geniroh",
            },
        ]
        parsed = _load_yaml_optional(KLAUS_VARS)
        if parsed is not None:
            self.assertIsInstance(parsed, dict)
            self.assertEqual(parsed, {"ssh_config_host_overrides": expected_overrides})
        else:
            text = KLAUS_VARS.read_text(encoding="utf-8")
            self.assertIn("ssh_config_host_overrides:", text)
            for expected in (
                '"nas-prod-0.internal.klaus.geniroh.com"',
                '"frigate.internal.klaus.geniroh.com"',
                '"frigate-prod-0.internal.klaus.geniroh.com"',
                'user: "geniroh"',
            ):
                self.assertIn(expected, text)

    def test_playbook_guards_submodule_loads_site_vars_and_prepends_cli_overrides(
        self,
    ) -> None:
        parsed = _load_yaml_optional(PLAYBOOK)
        if parsed is not None:
            self.assertIsInstance(parsed, list)
            self.assertGreaterEqual(len(parsed), 2)
            workstation_play = parsed[1]
            self.assertIsInstance(workstation_play, dict)
            pre_tasks = workstation_play["pre_tasks"]
            self.assertIsInstance(pre_tasks, list)

            for task in pre_tasks:
                self.assertIn("always", task.get("tags", []))

            stat_idx = _find_task_index(pre_tasks, "ansible.builtin.stat")
            slurp_idx = _find_task_index(pre_tasks, "ansible.builtin.slurp")
            include_idx = _find_task_index(pre_tasks, "ansible.builtin.include_vars")
            set_fact_idx = _find_task_index(pre_tasks, "ansible.builtin.set_fact")
            self.assertLess(stat_idx, slurp_idx)
            self.assertLess(slurp_idx, include_idx)
            self.assertLess(include_idx, set_fact_idx)

            stat_task = pre_tasks[stat_idx]
            self.assertEqual(
                stat_task["ansible.builtin.stat"]["path"],
                "{{ playbook_dir }}/roles/ssh_certificates/defaults/main.yml",
            )
            self.assertEqual(stat_task["delegate_to"], "localhost")
            self.assertFalse(stat_task["become"])

            slurp_task = pre_tasks[slurp_idx]
            self.assertEqual(
                slurp_task["ansible.builtin.slurp"]["src"],
                "{{ playbook_dir }}/roles/ssh_certificates/defaults/main.yml",
            )
            self.assertEqual(slurp_task["delegate_to"], "localhost")
            self.assertFalse(slurp_task["become"])

            guard_assert_tasks = [
                t for t in pre_tasks[:include_idx] if "ansible.builtin.assert" in t
            ]
            self.assertEqual(len(guard_assert_tasks), 2)
            defaults_assert = guard_assert_tasks[1]["ansible.builtin.assert"]
            defaults_assert_that = defaults_assert["that"]
            self.assertIn(
                "'ssh_config_default_user' in ssh_certificates_role_defaults",
                defaults_assert_that,
            )
            self.assertIn(
                "'ssh_config_host_overrides' in ssh_certificates_role_defaults",
                defaults_assert_that,
            )

            include_loop = pre_tasks[include_idx]["loop"]
            self.assertIn(
                "'vars/workstation_' ~ (env | lower) ~ '_' ~ (site | lower) ~ '.yml'",
                include_loop,
            )
            self.assertIn("'vars/workstation_' ~ (site | lower) ~ '.yml'", include_loop)
            self.assertIn("'skip': true", include_loop)
            self.assertIn("env is match('^[A-Za-z0-9_-]+$')", include_loop)
            self.assertIn("site is match('^[A-Za-z0-9_-]+$')", include_loop)

            set_fact_task = pre_tasks[set_fact_idx]
            self.assertEqual(
                set_fact_task["when"],
                "cli_ssh_config_host_overrides is defined",
            )
            self.assertEqual(
                set_fact_task["ansible.builtin.set_fact"]["ssh_config_host_overrides"],
                "{{ (cli_ssh_config_host_overrides | default([])) + (ssh_config_host_overrides | default([])) }}",
            )
        else:
            text = PLAYBOOK.read_text(encoding="utf-8")
            for expected in (
                "ansible.builtin.stat:",
                "{{ playbook_dir }}/roles/ssh_certificates/defaults/main.yml",
                "ansible.builtin.slurp:",
                "'ssh_config_default_user' in ssh_certificates_role_defaults",
                "'ssh_config_host_overrides' in ssh_certificates_role_defaults",
                "ansible.builtin.include_vars:",
                "'vars/workstation_' ~ (env | lower) ~ '_' ~ (site | lower) ~ '.yml'",
                "'vars/workstation_' ~ (site | lower) ~ '.yml'",
                "'skip': true",
                "env is match('^[A-Za-z0-9_-]+$')",
                "site is match('^[A-Za-z0-9_-]+$')",
                "ansible.builtin.set_fact:",
                "when: cli_ssh_config_host_overrides is defined",
                "{{ (cli_ssh_config_host_overrides | default([])) + (ssh_config_host_overrides | default([])) }}",
                "- always",
            ):
                self.assertIn(expected, text)

    def _run_wrapper_with_stub_ansible(
        self,
        extra_args: list[str],
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory(prefix="ssh_certs_wrapper_test_") as tmp:
            tmp_path = Path(tmp)
            capture_file = tmp_path / "argv.json"
            stub_bin = tmp_path / "bin"
            stub_bin.mkdir()
            stub_ansible = stub_bin / "ansible-playbook"
            stub_ansible.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                "with open(os.environ['CAPTURE_FILE'], 'w', encoding='utf-8') as f:\n"
                "    json.dump(sys.argv[1:], f)\n",
                encoding="utf-8",
            )
            stub_ansible.chmod(stub_ansible.stat().st_mode | stat.S_IXUSR)

            env = os.environ.copy()
            python_bin = str(Path(sys.executable).parent)
            env["PATH"] = f"{stub_bin}:{python_bin}:{env['PATH']}"
            env["CAPTURE_FILE"] = str(capture_file)

            proc = subprocess.run(
                [
                    str(SCRIPT),
                    "--host",
                    "localhost",
                    "--site",
                    "klaus",
                    "--env",
                    "prod",
                    "--user",
                    "geniroh",
                    "--domain",
                    "*klaus.geniroh.com",
                    "--add_root",
                    *extra_args,
                ],
                cwd=ANSIBLE_DIR,
                env=env,
                input="y\n",
                capture_output=True,
                text=True,
                check=False,
            )
            captured = (
                json.loads(capture_file.read_text(encoding="utf-8"))
                if capture_file.exists()
                else []
            )
            return proc, captured

    @staticmethod
    def _extract_extra_vars(argv: list[str]) -> dict[str, object]:
        idx = argv.index("--extra-vars")
        return json.loads(argv[idx + 1])

    def test_wrapper_omits_override_extra_vars_by_default_so_site_vars_apply(
        self,
    ) -> None:
        proc, argv = self._run_wrapper_with_stub_ansible(["--tags", "accept_host_ca"])
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("--tags", argv)
        self.assertIn("accept_host_ca", argv)
        extra_vars = self._extract_extra_vars(argv)
        self.assertEqual(extra_vars["site"], "klaus")
        self.assertEqual(extra_vars["env"], "prod")
        self.assertEqual(extra_vars["user"], "geniroh")
        self.assertEqual(extra_vars["domain"], "*klaus.geniroh.com")
        self.assertEqual(extra_vars["principals"], "geniroh,root")
        self.assertNotIn("ssh_config_host_overrides", extra_vars)
        self.assertNotIn("cli_ssh_config_host_overrides", extra_vars)
        self.assertNotIn("ssh_config_default_user", extra_vars)

    def test_wrapper_serializes_cli_host_user_and_default_ssh_user_flags(self) -> None:
        proc, argv = self._run_wrapper_with_stub_ansible(
            [
                "--default_ssh_user",
                "_ops-1.0",
                "--host_user",
                "nas-prod-0.internal.klaus.geniroh.com,frigate.internal.klaus.geniroh.com=geniroh",
                "--host_user",
                "!watt.klaus.geniroh.com,nas-*.internal.klaus.geniroh.com,frigate-?.internal.klaus.geniroh.com=deploy",
            ],
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        extra_vars = self._extract_extra_vars(argv)
        self.assertEqual(extra_vars["ssh_config_default_user"], "_ops-1.0")
        self.assertNotIn("ssh_config_host_overrides", extra_vars)
        self.assertEqual(
            extra_vars["cli_ssh_config_host_overrides"],
            [
                {
                    "hosts": [
                        "nas-prod-0.internal.klaus.geniroh.com",
                        "frigate.internal.klaus.geniroh.com",
                    ],
                    "user": "geniroh",
                },
                {
                    "hosts": [
                        "!watt.klaus.geniroh.com",
                        "nas-*.internal.klaus.geniroh.com",
                        "frigate-?.internal.klaus.geniroh.com",
                    ],
                    "user": "deploy",
                },
            ],
        )

    def test_wrapper_rejects_malformed_flags_and_arguments(self) -> None:
        cases: list[tuple[list[str], str]] = [
            # Flag-swallowing and missing option values (including EOF)
            (
                ["--default_ssh_user", "--tags", "accept_host_ca"],
                r"Option --default_ssh_user requires a value",
            ),
            (["--default_ssh_user"], r"Option --default_ssh_user requires a value"),
            (["--default_ssh_user", ""], r"Option --default_ssh_user requires a value"),
            (
                ["--default_ssh_user", "-evil"],
                r"Option --default_ssh_user requires a value",
            ),
            (["--host_user"], r"Option --host_user requires a value"),
            (["--host_user", ""], r"Option --host_user requires a value"),
            (["--host_user", "--foo=bar"], r"Option --host_user requires a value"),
            (["--tags"], r"Option --tags requires a value"),
            (["--tags", "--add_root"], r"Option --tags requires a value"),
            # Unexpected trailing positional arguments
            (["stray-positional"], r"Unexpected argument\(s\): stray-positional"),
            (
                ["--tags", "accept_host_ca", "extra-arg"],
                r"Unexpected argument\(s\): extra-arg",
            ),
            # Invalid usernames (leading dot, dots, spaces, leading hyphen, newline, equals)
            (["--default_ssh_user", "."], r"Invalid --default_ssh_user"),
            (["--default_ssh_user", ".."], r"Invalid --default_ssh_user"),
            (["--default_ssh_user", ".hidden"], r"Invalid --default_ssh_user"),
            (["--default_ssh_user", "bad user"], r"Invalid --default_ssh_user"),
            (["--default_ssh_user", "üser"], r"Invalid --default_ssh_user"),
            (
                ["--default_ssh_user", "ops\nProxyCommand=evil"],
                r"Invalid --default_ssh_user",
            ),
            (["--host_user", "nas.example.com=-evil"], r"Invalid --host_user"),
            (["--host_user", "nas.example.com=--tags"], r"Invalid --host_user"),
            (["--host_user", "nas.example.com=."], r"Invalid --host_user"),
            (["--host_user", "nas.example.com=.."], r"Invalid --host_user"),
            (["--host_user", "nas.example.com=bad user"], r"Invalid --host_user"),
            (["--host_user", "nas.example.com=üser"], r"Invalid --host_user"),
            (["--host_user", "nås.example.com=geniroh"], r"Invalid host pattern"),
            (["--host_user", "a=b=c"], r"Invalid --host_user"),
            # Embedded / trailing newlines and carriage returns in --host_user
            (
                ["--host_user", "nas.example.com\nProxyCommand evil=geniroh"],
                r"Invalid --host_user.*newlines",
            ),
            (
                ["--host_user", "nas.example.com\n=geniroh"],
                r"Invalid --host_user.*newlines",
            ),
            (
                ["--host_user", "nas.example.com=geniroh\n"],
                r"Invalid --host_user.*newlines",
            ),
            (
                ["--host_user", "nas.example.com\r=geniroh"],
                r"Invalid --host_user.*newlines",
            ),
            # Malformed CSV / equals / disallowed pattern chars
            (["--host_user", "missing-equals"], r"Invalid --host_user"),
            (["--host_user", "=geniroh"], r"Invalid --host_user"),
            (["--host_user", "nas.example.com="], r"Invalid --host_user"),
            (
                ["--host_user", "nas.example.com,=geniroh"],
                r"Invalid --host_user.*empty",
            ),
            (
                ["--host_user", ",nas.example.com=geniroh"],
                r"Invalid --host_user.*empty",
            ),
            (
                ["--host_user", "a.example.com,,b.example.com=geniroh"],
                r"Invalid --host_user.*empty",
            ),
            (["--host_user", "bad host=geniroh"], r"Invalid host pattern"),
            (["--host_user", "nas-[0-9].example.com=geniroh"], r"Invalid host pattern"),
            # Negation-only, bare/malformed '!', bare '*', leading '-' host tokens
            (
                ["--host_user", "!watt.klaus.geniroh.com=geniroh"],
                r"Invalid --host_user.*non-negated",
            ),
            (["--host_user", "!=geniroh"], r"Invalid host pattern"),
            (["--host_user", "!!foo.example.com=geniroh"], r"Invalid host pattern"),
            (["--host_user", "foo!bar.example.com=geniroh"], r"Invalid host pattern"),
            (["--host_user", "*=geniroh"], r"Invalid host pattern"),
            (["--host_user", "!*,nas.example.com=geniroh"], r"Invalid host pattern"),
            (
                ["--host_user", "nas.example.com,-bad.example.com=geniroh"],
                r"Invalid host pattern",
            ),
            (
                ["--host_user", "!-bad.example.com,nas.example.com=geniroh"],
                r"Invalid host pattern",
            ),
        ]
        for bad_args, expected_error_regex in cases:
            with self.subTest(bad_args=bad_args):
                proc, captured = self._run_wrapper_with_stub_ansible(bad_args)
                self.assertNotEqual(
                    proc.returncode,
                    0,
                    msg=f"Expected non-zero exit for {bad_args}, stderr={proc.stderr!r}",
                )
                self.assertEqual(
                    captured,
                    [],
                    msg=f"ansible-playbook must not be invoked for {bad_args}, got {captured!r}",
                )
                self.assertRegex(
                    proc.stderr,
                    expected_error_regex,
                    msg=f"Unexpected stderr for {bad_args}: {proc.stderr!r}",
                )

    def test_pinned_submodule_defines_host_override_defaults(self) -> None:
        """Enforce that the pinned ssh_certificates submodule supports host User overrides."""
        require_submodules = os.environ.get(
            "REQUIRE_SUBMODULES",
            "",
        ).strip().lower() in {
            "1",
            "true",
            "yes",
        }
        if not require_submodules and not ROLE_DEFAULTS.is_file():
            self.skipTest(
                "ssh_certificates submodule not checked out "
                "(set REQUIRE_SUBMODULES=1 to require it)",
            )

        self.assertTrue(
            ROLE_DEFAULTS.is_file(),
            msg=(
                f"Expected pinned submodule defaults at {ROLE_DEFAULTS}; "
                "run `git submodule update --init --recursive`."
            ),
        )
        self.assertTrue(
            ROLE_TASKS_MAIN.is_file(),
            msg=(
                f"Expected pinned submodule tasks at {ROLE_TASKS_MAIN}; "
                "run `git submodule update --init --recursive`."
            ),
        )

        parsed_defaults = _load_yaml_optional(ROLE_DEFAULTS)
        if parsed_defaults is not None:
            self.assertIsInstance(parsed_defaults, dict)
            self.assertIn(
                "ssh_config_default_user",
                parsed_defaults,
                msg=(
                    "Pinned ssh_certificates submodule does not define "
                    "`ssh_config_default_user` in defaults/main.yml "
                    "(requires genirohtea/ssh-certs-ansible#4)."
                ),
            )
            self.assertIn(
                "ssh_config_host_overrides",
                parsed_defaults,
                msg=(
                    "Pinned ssh_certificates submodule does not define "
                    "`ssh_config_host_overrides` in defaults/main.yml "
                    "(requires genirohtea/ssh-certs-ansible#4)."
                ),
            )
        else:
            defaults_text = _strip_yaml_comments(
                ROLE_DEFAULTS.read_text(encoding="utf-8"),
            )
            self.assertRegex(
                defaults_text,
                r"(?m)^ssh_config_default_user:",
                msg=(
                    "Pinned ssh_certificates submodule does not define "
                    "`ssh_config_default_user:` in defaults/main.yml "
                    "(requires genirohtea/ssh-certs-ansible#4)."
                ),
            )
            self.assertRegex(
                defaults_text,
                r"(?m)^ssh_config_host_overrides:",
                msg=(
                    "Pinned ssh_certificates submodule does not define "
                    "`ssh_config_host_overrides:` in defaults/main.yml "
                    "(requires genirohtea/ssh-certs-ansible#4)."
                ),
            )

        parsed_tasks = _load_yaml_optional(ROLE_TASKS_MAIN)
        if parsed_tasks is not None:
            self.assertIsInstance(parsed_tasks, list)
            accept_tasks = [
                task
                for play_block in parsed_tasks
                if isinstance(play_block, dict)
                for task in play_block.get("block", [])
                if isinstance(task, dict)
                and isinstance(task.get("ansible.builtin.include_tasks"), dict)
                and task["ansible.builtin.include_tasks"].get("file")
                == "accept_host_ca.yml"
            ]
            self.assertEqual(
                len(accept_tasks),
                1,
                msg="Expected one include_tasks entry for accept_host_ca.yml in tasks/main.yml",
            )
            raw_tags = accept_tasks[0].get("tags", [])
            tags = [raw_tags] if isinstance(raw_tags, str) else list(raw_tags)
            self.assertIn(
                "accept_host_ca",
                tags,
                msg=(
                    "Pinned ssh_certificates submodule tasks/main.yml does not tag "
                    "accept_host_ca.yml include_tasks with `accept_host_ca` "
                    "(requires genirohtea/ssh-certs-ansible#4)."
                ),
            )
        else:
            tasks_text = _strip_yaml_comments(
                ROLE_TASKS_MAIN.read_text(encoding="utf-8"),
            )
            task_chunks = re.split(r"(?m)^(?=\s*-\s+name:)", tasks_text)
            matching = [
                chunk
                for chunk in task_chunks
                if 'file: "accept_host_ca.yml"' in chunk
                or "file: accept_host_ca.yml" in chunk
            ]
            self.assertEqual(
                len(matching),
                1,
                msg="Expected one include_tasks entry for accept_host_ca.yml in tasks/main.yml",
            )
            self.assertRegex(
                matching[0],
                r"(?m)(^\s*-\s+accept_host_ca\s*$|^\s*tags:\s*(?:accept_host_ca|\[[^\]]*\baccept_host_ca\b[^\]]*\])\s*$)",
                msg=(
                    "Pinned ssh_certificates submodule tasks/main.yml does not tag "
                    "accept_host_ca.yml include_tasks with `accept_host_ca` "
                    "(requires genirohtea/ssh-certs-ansible#4)."
                ),
            )

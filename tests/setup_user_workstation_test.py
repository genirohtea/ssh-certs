"""Tests for workstation playbook, prod/klaus overrides, and wrapper script."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ANSIBLE_DIR = REPO_ROOT / "ansible"
PLAYBOOK = ANSIBLE_DIR / "setup_user_workstation.yml"
SCRIPT = ANSIBLE_DIR / "setup_user_workstation.sh"
KLAUS_VARS = ANSIBLE_DIR / "vars" / "workstation_prod_klaus.yml"


class SetupUserWorkstationTest(unittest.TestCase):
    """Verify workstation override wiring and wrapper script extra-vars handling."""

    def test_klaus_workstation_vars_configure_nixos_hosts_for_geniroh(self) -> None:
        text = KLAUS_VARS.read_text(encoding="utf-8")
        self.assertIn("ssh_config_host_overrides:", text)
        for expected in (
            '"nas-prod-0.internal.klaus.geniroh.com"',
            '"frigate.internal.klaus.geniroh.com"',
            '"frigate-prod-0.internal.klaus.geniroh.com"',
            'user: "geniroh"',
        ):
            self.assertIn(expected, text)

    def test_playbook_loads_site_vars_with_always_tag_and_safe_names(self) -> None:
        text = PLAYBOOK.read_text(encoding="utf-8")
        self.assertIn("ansible.builtin.include_vars:", text)
        self.assertIn("'vars/workstation_' ~ env ~ '_' ~ site ~ '.yml'", text)
        self.assertIn("'vars/workstation_' ~ site ~ '.yml'", text)
        self.assertIn("'skip': true", text)
        self.assertIn("env is match('^[A-Za-z0-9_-]+$')", text)
        self.assertIn("site is match('^[A-Za-z0-9_-]+$')", text)
        self.assertIn("- always", text)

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
            env["PATH"] = f"{stub_bin}:{env['PATH']}"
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
        extra_vars = self._extract_extra_vars(argv)
        self.assertEqual(extra_vars["site"], "klaus")
        self.assertEqual(extra_vars["env"], "prod")
        self.assertEqual(extra_vars["user"], "geniroh")
        self.assertEqual(extra_vars["domain"], "*klaus.geniroh.com")
        self.assertEqual(extra_vars["principals"], "geniroh,root")
        self.assertNotIn("ssh_config_host_overrides", extra_vars)
        self.assertNotIn("ssh_config_default_user", extra_vars)

    def test_wrapper_serializes_host_user_and_default_ssh_user_flags(self) -> None:
        proc, argv = self._run_wrapper_with_stub_ansible(
            [
                "--default_ssh_user",
                "ops",
                "--host_user",
                "nas-prod-0.internal.klaus.geniroh.com,frigate.internal.klaus.geniroh.com=geniroh",
                "--host_user",
                "bastion.internal.klaus.geniroh.com=deploy",
            ],
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        extra_vars = self._extract_extra_vars(argv)
        self.assertEqual(extra_vars["ssh_config_default_user"], "ops")
        self.assertEqual(
            extra_vars["ssh_config_host_overrides"],
            [
                {
                    "hosts": [
                        "nas-prod-0.internal.klaus.geniroh.com",
                        "frigate.internal.klaus.geniroh.com",
                    ],
                    "user": "geniroh",
                },
                {
                    "hosts": ["bastion.internal.klaus.geniroh.com"],
                    "user": "deploy",
                },
            ],
        )

    def test_wrapper_rejects_malformed_host_user_and_default_ssh_user(self) -> None:
        for bad_args in (
            ["--host_user", "missing-equals"],
            ["--host_user", "=geniroh"],
            ["--host_user", "nas.example.com="],
            ["--host_user", "nas.example.com,=geniroh"],
            ["--host_user", ",nas.example.com=geniroh"],
            ["--host_user", "bad host=geniroh"],
            ["--host_user", "nas.example.com=bad user"],
            ["--default_ssh_user", ""],
            ["--default_ssh_user", "bad user"],
        ):
            with self.subTest(bad_args=bad_args):
                proc, _ = self._run_wrapper_with_stub_ansible(bad_args)
                self.assertNotEqual(
                    proc.returncode,
                    0,
                    msg=f"Expected failure for {bad_args}",
                )

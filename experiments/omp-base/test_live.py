"""Check account isolation and the model directory without real credentials or network."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live
import api_keys


class LiveTests(unittest.TestCase):
    def setUp(self):
        environment = self.mock(live, "os")
        environment.name = "nt"
        environment.environ = {live.KEY_ENV: "default-fixture"}
        self.read = self.mock(live, "read_key", return_value="profile-fixture")
        self.launch = self.mock(live.subprocess, "run")
        self.launch.return_value.returncode = 0
        self.connect = self.mock(live, "HTTPSConnection")
        self.connection = self.connect.return_value
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def mock(self, target, name, **kwargs):
        scoped = patch.object(target, name, **kwargs)
        self.addCleanup(scoped.stop)
        return scoped.start()

    def invoke(self, *args):
        output = StringIO()
        with patch.object(sys, "argv", ["live.py", *args]), redirect_stdout(output), redirect_stderr(output):
            try:
                code = live.main()
            except SystemExit as error:
                code = error.code
        self.assertNotIn("profile-fixture", output.getvalue())
        self.assertNotIn("default-fixture", output.getvalue())
        return code, output.getvalue()

    def test_legacy_credential_name_is_unchanged(self):
        url = live.GATEWAY
        target = f"Banyu/API/{url}#{hashlib.sha256(url.encode()).hexdigest()}"
        self.assertEqual(api_keys.credential_target(url + "/"), target)
        self.assertNotEqual(api_keys.credential_target(url, profile="gpt"), target)
        with self.assertRaises(ValueError):
            api_keys.credential_target(url, profile="other")

    def test_gpt_uses_only_its_credential_and_explicit_model(self):
        for choice, expected in [("astra", "gpt-6.3-astra"), ("sol", "gpt-6.2-sol"),
                                 ("gpt-6.1-terra", "gpt-6.1-terra")]:
            with self.subTest(choice=choice):
                self.assertEqual(self.invoke("--profile", "gpt", "--model", choice)[0], 0)
                self.read.assert_called_with(live.GATEWAY, profile="gpt")
                args, options = self.launch.call_args
                self.assertEqual(args[0][-3:], [expected, "all", "archive"])
                self.assertEqual(json.loads(options["input"])["key"], "profile-fixture")
                self.assertNotIn(live.KEY_ENV, options["env"])
                self.assertNotIn("profile-fixture", str((args, options["env"])))
                self.assertNotIn("default-fixture", str((args, options)))
        self.connect.assert_not_called()

    def test_default_preserves_original_alias_and_env(self):
        self.assertEqual(self.invoke("--model", "astra", "--case", "ready")[0], 0)
        self.read.assert_not_called()
        args, options = self.launch.call_args
        self.assertEqual(args[0][-3:], ["gpt-6.2-astra", "ready", "archive"])
        self.assertEqual(json.loads(options["input"])["key"], "default-fixture")
        self.assertEqual(json.loads(options["input"])["task"], "555")
        self.assertNotIn(live.KEY_ENV, options["env"])

    def test_x1_selects_the_archive_without_changing_the_model(self):
        self.assertEqual(self.invoke("--profile", "gpt", "--model", "astra", "--task", "x1", "--case", "compare")[0], 0)
        args, options = self.launch.call_args
        self.assertEqual(args[0][-3:], ["gpt-6.3-astra", "compare", "archive"])
        self.assertEqual(json.loads(options["input"])["task"], "x1")
        self.assertNotIn(live.KEY_ENV, options["env"])

    def test_pcb_cases_are_archive_only(self):
        self.assertNotEqual(self.invoke('--model', 'astra', '--task', 'pcb', '--fresh')[0], 0)
        self.assertNotEqual(self.invoke('--model', 'astra', '--task', 'pcb', '--case', 'b')[0], 0)
        self.launch.assert_not_called()
        self.assertEqual(self.invoke('--model', 'astra', '--task', 'pcb', '--case', 'sdio')[0], 0)
        args, options = self.launch.call_args
        self.assertEqual(args[0][-2:], ['sdio', 'archive'])
        self.assertEqual(json.loads(options['input'])['task'], 'pcb')

    def test_missing_profile_never_falls_back(self):
        self.read.return_value = None
        self.assertNotEqual(self.invoke("--profile", "gpt", "--model", "sol")[0], 0)
        self.read.assert_called_once_with(live.GATEWAY, profile="gpt")
        self.launch.assert_not_called()
        self.connect.assert_not_called()

    def test_directory_filters_untrusted_fields_and_never_starts_bun(self):
        self.response.read.return_value = json.dumps({"data": [
            {"id": "gpt-6.2-sol", "owner": "profile-fixture"}, {"id": "gpt-6.2-sol"},
            {"id": "gpt-1-profile-fixture"}, {"id": "other"}, {"id": "gpt-2\n"}, {}, None,
        ]}).encode()
        code, output = self.invoke("--profile", "gpt", "--list-models")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output), {"profile": "gpt", "models": ["gpt-6.2-sol"]})
        self.connect.assert_called_once_with("platform.lantian.pro", timeout=15)
        self.connection.request.assert_called_once_with("GET", "/v1/models", headers={
            "Authorization": "Bearer profile-fixture", "Accept": "application/json"})
        self.connection.close.assert_called_once()
        self.launch.assert_not_called()

    def test_directory_error_and_redirect_do_not_retry_or_print_body(self):
        for status in [302, 403]:
            with self.subTest(status=status):
                self.response.status = status
                self.connection.request.reset_mock()
                code, output = self.invoke("--profile", "gpt", "--list-models")
                self.assertEqual(code, 1)
                self.assertIn(str(status), output)
                self.connection.request.assert_called_once()
                self.response.read.assert_not_called()
        self.launch.assert_not_called()

    def test_invalid_inputs_stop_before_loading_credentials(self):
        for args in [("--profile", "gpt", "--model", "gpt-1/path"), ("--list-models", "--fresh"),
                     ("--model", "gpt-6.3-astra"), ("--list-models", "--request", "4 s"),
                     ("--model", "astra", "--task", "x1", "--fresh"), ("--list-models", "--task", "x1"),
                     ("--model", "astra", "--case", "b"), ("--model", "astra", "--task", "x1", "--case", "ready")]:
            self.assertNotEqual(self.invoke(*args)[0], 0)
        self.read.assert_not_called()
        self.connect.assert_not_called()
        self.launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()

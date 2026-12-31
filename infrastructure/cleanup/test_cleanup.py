import tempfile
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch

from infrastructure.cleanup import cleanup as tool

ACCOUNT = "123456789012"


class CleanupTests(unittest.TestCase):
    def test_provider_must_match_lock_and_platform(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(tool, "ROOT", Path(temp)):
            folder = Path(temp)
            (folder / ".terraform.lock.hcl").write_text(
                'provider "registry.terraform.io/hashicorp/aws" {\n version = "5.100.0"\n}')
            mirror = folder / "terraform/.terraform/providers"
            package = mirror / "registry.terraform.io/hashicorp/aws/5.100.0/darwin_arm64"
            package.mkdir(parents=True)
            self.assertEqual(tool.provider_flags(folder, "darwin_arm64"), [])
            (package / "terraform-provider-aws_v5.100.0_x5").touch()
            self.assertEqual(tool.provider_flags(folder, "linux_amd64"), [])
            self.assertEqual(tool.provider_flags(folder, "darwin_arm64"), [f"-plugin-dir={mirror}"])

    def test_unrelated_state_and_active_lock(self):
        for key in ["another/project", tool.KEY + ".tflock"]:
            s3 = MagicMock()
            s3.get_paginator.return_value.paginate.return_value = [
                {"Versions": [{"Key": key, "VersionId": "1", "IsLatest": True}]}
            ]
            with self.assertRaises(RuntimeError):
                tool.versions(s3, {})

    def test_history_includes_old_locks_and_delete_markers(self):
        s3 = MagicMock()
        s3.get_paginator.return_value.paginate.return_value = [
            {"Versions": [{"Key": tool.KEY + ".tflock", "VersionId": "1", "IsLatest": False}]},
            {"DeleteMarkers": [{"Key": tool.KEY, "VersionId": "2"}]},
        ]
        self.assertEqual(len(tool.versions(s3, {})), 2)

    def test_wrong_role_and_unsafe_plan(self):
        change = {"address": "aws_iam_role.github",
                  "change": {"actions": ["delete"], "before": {"arn": "wrong"}}}
        with self.assertRaises(RuntimeError):
            tool.validate_changes([change], "bootstrap", ACCOUNT)
        change["change"]["actions"] = ["update"]
        with self.assertRaises(RuntimeError):
            tool.validate_changes([change], "production", ACCOUNT)

    def test_shared_provider(self):
        iam = MagicMock()
        iam.get_paginator.return_value.paginate.return_value = [
            {"Roles": [{"RoleName": "other", "AssumeRolePolicyDocument": {"Federated": "shared"}}]}
        ]
        with self.assertRaises(RuntimeError):
            tool.check_provider(iam, {tool.PROVIDER: {"arn": "shared"}})

    def test_unpaused_airflow_explains_blocker(self):
        ssm = MagicMock()
        ssm.get_waiter.return_value.wait.side_effect = tool.WaiterError(
            name="command_executed", reason="Failed",
            last_response={"StandardErrorContent": "Pause towersense and wait for active batches."},
        )
        with self.assertRaisesRegex(RuntimeError, "Pause the production towersense DAG"):
            tool.check_idle(ssm, "i-test")

    def test_disk_must_have_marker(self):
        ec2 = MagicMock()
        ec2.describe_volumes.return_value = {"Volumes": [{"Attachments": []}]}
        with self.assertRaises(RuntimeError):
            tool.remove_disk(ec2, "vol-test", "project")
        ec2.delete_volume.assert_not_called()

    @patch.object(tool.boto3, "client")
    def test_confirmation(self, client):
        client.return_value.get_caller_identity.return_value = {"Account": ACCOUNT}
        with self.assertRaises(RuntimeError):
            tool.cleanup("full", ACCOUNT, "DELETE production " + ACCOUNT, None)
        client.assert_called_once_with("sts")

    def test_modes(self):
        for mode in ("preview", "production", "full"):
            with self.subTest(mode=mode), patch.object(tool.boto3, "client") as client, \
                    patch.object(tool, "Plan") as plan, patch.object(tool, "check_stacks_gone"), \
                    patch.object(tool, "ROOT") as root:
                aws = client.return_value
                aws.get_caller_identity.return_value = {"Account": ACCOUNT}
                aws.list_objects_v2.return_value = {"Contents": [{"Key": tool.KEY}]}
                aws.get_object.return_value["Body"].read.return_value = '{"resources":[]}'
                root.__truediv__.return_value.read_text.return_value = '{}'
                production, bootstrap = MagicMock(), MagicMock()
                plan.side_effect = [production, bootstrap]
                tool.cleanup(mode, ACCOUNT, f"DELETE {mode} {ACCOUNT}", None)
                self.assertEqual(production.apply.called, mode != "preview")
                self.assertEqual(bootstrap.apply.called, mode == "full")
                self.assertEqual(aws.delete_bucket.called, mode == "full")

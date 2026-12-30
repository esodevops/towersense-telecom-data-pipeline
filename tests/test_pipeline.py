from importlib import import_module
import unittest
from unittest.mock import patch
from types import SimpleNamespace

complaints = import_module("ai-ml.complaints")
mask, classify, predict = complaints.mask, complaints.classify, complaints.predict
examples = import_module("ai-ml.examples").examples


class TestLabels(unittest.TestCase):
    def test_mask(self):
        self.assertEqual(mask("Slow mobile data - Jane Doe +27 711234567"), "slow mobile data")
        self.assertEqual(mask("Jane Doe 0711234567"), "")

    def test_examples(self):
        for phrase, *labels in examples:
            self.assertEqual(predict(mask(phrase)), tuple(labels))

    @patch.dict("os.environ", {"BEDROCK_MODEL":"test", "AI_LIMIT":"1"})
    @patch("boto3.client")
    def test_limit(self, client):
        call = client.return_value.converse
        call.return_value = {"output":{"message":{"content":[{"text":'["data","negative","medium"]'}]}}}
        rows = [SimpleNamespace(complaint_id=str(i), complaint_text="slow mobile data - Mary") for i in range(3)]
        self.assertEqual([row[-1] for row in classify(rows)], ["bedrock","local","local"])
        self.assertEqual(call.call_count, 1)
        self.assertNotIn("Mary", str(call.call_args))


class TestStorage(unittest.TestCase):
    @patch.dict("os.environ", {"S3_BUCKET": "example"})
    @patch("boto3.resource")
    def test_layer_paths(self, resource):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from contextlib import chdir
        from src.cloud import publish

        bucket = resource.return_value.Bucket.return_value
        paths = {
            "bronze": "bronze",
            "silver/towers": "silver/towers",
            "rejects/towers": "silver/rejects/towers",
            "gold/triage": "gold/triage",
            "alerts": "gold/alerts",
        }
        with TemporaryDirectory() as folder, chdir(folder):
            for source in paths:
                batch = Path("data", source, "batch_id=2026-12-01")
                batch.mkdir(parents=True)
                (batch / "example.csv").touch()
            publish("2026-12-01", ["bronze", "silver", "rejects", "gold", "alerts"])

        keys = [call.args[1] for call in bucket.upload_file.call_args_list]
        expected = [f"towersense/{path}/batch_id=2026-12-01/example.csv" for path in paths.values()]
        self.assertCountEqual(keys, expected)


class TestAlerts(unittest.TestCase):
    @patch.dict("os.environ", {"ALERT_TABLE": "example"})
    @patch("boto3.resource")
    def test_update_same_tower(self, resource):
        from decimal import Decimal
        from pathlib import Path
        import yaml

        template = Path(__file__).resolve().parents[1] / "infrastructure" / "aws" / "alerts.yaml"
        stack = yaml.safe_load(template.read_text())
        namespace = {}
        exec(stack["Resources"]["Writer"]["Properties"]["Code"]["ZipFile"], namespace)
        handler = namespace["handler"]

        table = resource.return_value.Table.return_value
        alert = {"batch_id": "2026-12-01", "tower_id": "1", "drop_pct": 23.81}
        handler([alert], None)
        alert["drop_pct"] = 25.1
        self.assertEqual(handler([alert], None), {"processed": 1})
        table.put_item.assert_called_with(Item={
            "batch_id": "2026-12-01", "tower_id": "1", "drop_pct": Decimal("25.1")
        })

    @patch.dict("os.environ", {"ALERT_FUNCTION": "example"})
    @patch("boto3.client")
    def test_lambda_error_stops_gold(self, client):
        from src.cloud import send_alerts

        client.return_value.invoke.return_value = {"FunctionError": "Unhandled", "Payload": client}
        with self.assertRaises(RuntimeError):
            send_alerts([])


class TestCleanup(unittest.TestCase):
    def test_s3_scope(self):
        from unittest.mock import Mock
        from infrastructure.terraform.cleanup import list_files

        s3 = Mock()
        s3.get_bucket_versioning.return_value = {}
        pages = s3.get_paginator.return_value
        pages.paginate.return_value = [
            {"Contents": [{"Key": "towersense/bronze/"}]},
            {"Contents": [{"Key": "towersense/silver/towers/part.parquet"}]},
        ]
        files = list_files(s3, "towersense-test", "123")
        self.assertEqual(files, [{"Key": "towersense/silver/towers/part.parquet"}])
        pages.paginate.return_value.append({"Contents": [{"Key": "personal/file"}]})
        with self.assertRaises(ValueError):
            list_files(s3, "towersense-test", "123")
        s3.delete_objects.assert_not_called()

    def test_batches_and_errors(self):
        from unittest.mock import Mock
        from infrastructure.terraform.cleanup import remove_files

        s3 = Mock()
        s3.delete_objects.return_value = {}
        files = [{"Key": f"towersense/gold/{i}"} for i in range(1001)]
        remove_files(s3, "towersense-test", "123", files)
        self.assertEqual(s3.delete_objects.call_count, 2)
        s3.delete_objects.return_value = {"Errors": [{"Code": "AccessDenied"}]}
        with self.assertRaises(RuntimeError):
            remove_files(s3, "towersense-test", "123", files)

    def test_wrong_account(self):
        from infrastructure.terraform.cleanup import check_state

        state = {"resources": [{
            "type": "aws_cloudformation_stack", "name": "alerts",
            "instances": [{"attributes": {"id": "arn:aws:cloudformation:eu-north-1:123:stack/towersense-cli-alerts/test"}}]
        }]}
        self.assertIsNone(check_state(state, "123", "eu-north-1"))
        with self.assertRaises(ValueError):
            check_state(state, "456", "eu-north-1")

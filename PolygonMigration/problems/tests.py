from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch, call

from django.test import SimpleTestCase, override_settings

from .storage import get_store, upload_pairs


class StorageTests(SimpleTestCase):
    def test_local_round_trip(self):
        with TemporaryDirectory() as directory, self.settings(
            BASE_DIR=Path(directory), STORAGE_PROVIDER="local"
        ):
            store = get_store()
            upload_pairs(store, 42, [{"input": "1 2\n", "output": "3\n"}])
            folder = Path(directory) / ".local-storage" / "test_cases/42"
            self.assertEqual((folder / "01").read_bytes(), b"1 2\n")
            self.assertEqual((folder / "01.a").read_bytes(), b"3\n")

    @override_settings(STORAGE_PROVIDER="azure", AZURE_CONTAINER_NAME="tests",
                       AZURE_STORAGE_CONNECTION_STRING="mock")
    @patch("azure.storage.blob.BlobServiceClient.from_connection_string")
    def test_azure_pair(self, connect):
        store = get_store()
        upload_pairs(store, 7, [{"input": "", "output": "ok"}])
        client = connect.return_value.get_container_client
        client.assert_called_once_with("tests")
        self.assertEqual(client.return_value.upload_blob.call_args_list, [
            call(name="test_cases/7/01", data=b"", overwrite=True),
            call(name="test_cases/7/01.a", data=b"ok", overwrite=True),
        ])

    def test_invalid_data_before_first_write(self):
        store = Mock()
        with self.assertRaises(ValueError):
            upload_pairs(store, 1, [{"input": "1", "output": "2"}, {}])
        store.put.assert_not_called()

    def test_failed_upload_propagates(self):
        store = Mock()
        store.put.side_effect = [None, IOError("offline")]
        with self.assertRaises(IOError):
            upload_pairs(store, 1, [{"input": "1", "output": "2"}])

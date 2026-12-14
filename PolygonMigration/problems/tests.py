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


class GoogleDriveTests(SimpleTestCase):
    @override_settings(GOOGLE_DRIVE_FOLDER_ID="demo-root")
    def test_upload_creates_nested_folders_and_updates_existing_file(self):
        from .drive_storage import GoogleDriveStore

        service = Mock()
        files = service.files.return_value
        files.list.return_value.execute.side_effect = [
            {"files": []}, {"files": []}, {"files": []},
            {"files": [{"id": "input-id"}]},
        ]
        files.create.return_value.execute.side_effect = [
            {"id": "test-root"}, {"id": "problem-root"}, {"id": "input-id"},
        ]
        store = GoogleDriveStore(service)
        store.put("test_cases/7/01", b"1 2\n")
        store.put("test_cases/7/01", b"3 4\n")
        bodies = [c.kwargs.get("body") for c in files.create.call_args_list]
        self.assertEqual(bodies, [
            {"name": "test_cases", "parents": ["demo-root"],
             "mimeType": "application/vnd.google-apps.folder"},
            {"name": "7", "parents": ["test-root"],
             "mimeType": "application/vnd.google-apps.folder"},
            {"name": "01", "parents": ["problem-root"]},
        ])
        self.assertEqual(files.update.call_args.kwargs["fileId"], "input-id")
        self.assertEqual(files.update.call_args.kwargs["media_body"].getbytes(0, 4), b"3 4\n")

    @override_settings(GOOGLE_DRIVE_FOLDER_ID="demo-root")
    def test_read_back_and_duplicate_detection(self):
        from .drive_storage import GoogleDriveStore

        service = Mock()
        files = service.files.return_value
        files.list.return_value.execute.side_effect = [
            {"files": [{"id": "test-root"}]},
            {"files": [{"id": "problem-root"}]},
            {"files": [{"id": "output-id"}]},
            {"files": [{"id": "duplicate-1"}, {"id": "duplicate-2"}]},
        ]
        files.get_media.return_value.execute.return_value = b"3\n"
        store = GoogleDriveStore(service)
        self.assertEqual(store.read("test_cases/7/01.a"), b"3\n")
        files.get_media.assert_called_once_with(fileId="output-id", supportsAllDrives=True)
        with self.assertRaises(ValueError):
            store.put("test_cases/7/01", b"1 2\n")

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch, call

from django.test import SimpleTestCase, override_settings

from .storage import get_store, upload_pairs
from .polygon_api import PolygonAPI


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


class FastStatementTests(SimpleTestCase):
    def test_preview_lists_every_test_but_downloads_only_samples(self):
        tests = [{"index": n, "useInStatements": n <= 2} for n in range(1, 37)]
        api = PolygonAPI()
        with patch.object(api, "_make_request", return_value=tests), patch.object(
            api, "_make_plain_request", return_value="sample content"
        ) as read:
            cases = api.get_preview_test_cases("69943", load_samples=True)
        self.assertEqual(len(cases), 36)
        self.assertEqual(read.call_count, 4)
        self.assertEqual(sum(c["content_loaded"] for c in cases), 2)
        self.assertFalse(cases[-1]["content_loaded"])

    def test_preview_sample_downloads_are_bounded(self):
        api = PolygonAPI()
        with patch.object(api, "_make_request", return_value=[
            {"index": n, "useInStatements": True} for n in range(1, 11)
        ]), patch.object(api, "_make_plain_request", return_value="data") as read:
            cases = api.get_preview_test_cases("1", load_samples=True)
        self.assertEqual(read.call_count, 6)
        self.assertEqual(sum(c["content_loaded"] for c in cases), 3)

    def test_initial_preview_never_downloads_files_even_with_samples(self):
        api = PolygonAPI()
        with patch.object(api, "_make_request", return_value=[{
            "index": 1, "useInStatements": True,
        }]), patch.object(api, "_make_plain_request") as read:
            cases = api.get_preview_test_cases("1")
        read.assert_not_called()
        self.assertFalse(cases[0]["content_loaded"])

    def test_preview_without_samples_does_not_download_regular_files(self):
        api = PolygonAPI()
        with patch.object(api, "_make_request", return_value=[{"index": 1}]), patch.object(
            api, "_make_plain_request"
        ) as read:
            cases = api.get_preview_test_cases("1")
        read.assert_not_called()
        self.assertFalse(cases[0]["content_loaded"])

    def test_statement_mapping_preserves_source_fields_without_a_package(self):
        api = PolygonAPI()
        with patch.object(api, "_make_request", return_value={
            "english": {"name": "A+B", "legend": "Add $a+b$.", "input": "Two integers.",
                        "output": "Their sum.", "notes": "Example.", "tutorial": "Add them."},
        }) as request:
            result = api.get_statement_data("69927")
        request.assert_called_once_with("problem.statements", {"problemId": "69927"})
        self.assertEqual(result, {
            "title": "A+B", "legend": "Add $a+b$.", "input_format": "Two integers.",
            "output_format": "Their sum.", "notes": "Example.", "editorial": "Add them.",
        })

    def test_missing_english_statement_fails_without_starting_a_download(self):
        with patch.object(PolygonAPI, "_make_request", return_value={"russian": {}}):
            with self.assertRaisesRegex(ValueError, "No english statement"):
                PolygonAPI().get_statement_data("1")

    def test_invalid_source_field_is_rejected(self):
        with patch.object(PolygonAPI, "_make_request", return_value={"english": {"legend": None}}):
            with self.assertRaisesRegex(ValueError, "Invalid statement field"):
                PolygonAPI().get_statement_data("1")

    @patch("problems.polygon_api.requests.Session.post")
    def test_duplicate_reads_share_one_call_within_an_action_only(self, post):
        post.return_value.json.return_value = {"status": "OK", "result": "std::ncmp.cpp"}
        api = PolygonAPI()
        self.assertEqual(api._make_request("problem.checker", {"problemId": "1"}), "std::ncmp.cpp")
        api._make_request("problem.checker", {"problemId": "1"})
        self.assertEqual(post.call_count, 1)
        PolygonAPI()._make_request("problem.checker", {"problemId": "1"})
        self.assertEqual(post.call_count, 2)

    @patch("problems.polygon_api.requests.Session.post")
    def test_working_copy_updates_are_never_memoized(self, post):
        post.return_value.json.return_value = {"status": "OK", "result": None}
        api = PolygonAPI()
        api._make_request("problem.updateWorkingCopy", {"problemId": "1"})
        api._make_request("problem.updateWorkingCopy", {"problemId": "1"})
        self.assertEqual(post.call_count, 2)
        api._make_request("problem.info", {"problemId": "1"})
        api._make_request("problem.updateWorkingCopy", {"problemId": "1"})
        api._make_request("problem.info", {"problemId": "1"})
        self.assertEqual(post.call_count, 5)

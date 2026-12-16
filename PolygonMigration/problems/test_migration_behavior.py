"""Characterize current behavior for review. These assertions are not desired product rules."""
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path

from django.test import TestCase, SimpleTestCase

from users.models import User
from .models import Problem, ProblemTestCase, SampleTestCase
from .polygon_api import PolygonAPI
from .storage import LocalStore, upload_pairs


class MigrationBehaviorTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            "migration-review@example.test", "test-password", username="review", is_staff=True
        )
        self.client.force_login(self.user)
        self.api_patch = patch("problems.views.PolygonAPI", autospec=True)
        self.api = self.api_patch.start().return_value
        self.addCleanup(self.api_patch.stop)
        self.api.get_problem_info.return_value = {
            "name": "Review problem", "timeLimit": 1000, "memoryLimit": 256,
        }
        self.api.get_statement_data.return_value = {
            "title": "Review problem", "legend": "Add integers.",
            "input_format": "", "output_format": "", "notes": "", "editorial": "",
        }
        self.api.get_custom_checker_info.return_value = None
        self.api._make_request.side_effect = lambda method, params: (
            "std::ncmp.cpp" if method == "problem.checker" else []
        )
        self.cases(1)

    def cases(self, count):
        data = [dict(index=i, input=f"{i} 1\n", output=f"{i + 1}\n",
                     is_sample=False, description=f"Case {i}") for i in range(1, count + 1)]
        self.api.get_all_test_cases.return_value = data
        self.api.get_test_cases_from_redis.return_value = data
        self.api.get_test_cases.return_value = data
        return data

    def post(self, action, polygon_id="900001"):
        return self.client.post("/", {"problem_id": polygon_id, action: "1",
                                       "difficulty": "easy", "tags": ["math", "implementation"]})

    def test_zero_samples_preserves_fifteen_regular_tests_in_test_case_action(self):
        self.cases(15)
        response = self.post("migrate_to_db")
        self.assertNotIn("error", response.context)
        problem = Problem.objects.get(polygon_id="900001")
        self.assertEqual(problem.test_case_count, 15)
        self.assertEqual(SampleTestCase.objects.filter(problem=problem).count(), 0)
        self.assertEqual(ProblemTestCase.objects.filter(problem=problem).count(), 0)
        response = self.post("migrate_test_cases_to_db")
        self.assertNotIn("error", response.context)
        self.assertEqual(ProblemTestCase.objects.filter(problem=problem).count(), 15)

    def test_initial_fetch_does_not_load_or_cache_regular_payloads(self):
        self.api.get_test_cases_from_redis.return_value = None
        preview = self.cases(15)
        self.api.get_test_cases_from_redis.return_value = None
        for case in preview:
            case.update(input="", output="", content_loaded=False)
        self.api.get_preview_test_cases.return_value = preview
        response = self.client.post("/", {"problem_id": "900001"})
        self.api.get_all_test_cases.assert_not_called()
        self.api.store_test_cases_in_redis.assert_not_called()
        self.assertFalse(response.context["test_content_complete"])
        self.assertContains(response, "Load all test content")
        self.assertContains(response, "Content loaded for 0 of 15 tests.")

    def test_explicit_full_load_downloads_and_caches_complete_payloads(self):
        self.cases(15)
        self.api.get_test_cases_from_redis.return_value = None
        response = self.client.post("/", {"problem_id": "900001", "load_all_tests": "1"})
        self.api.get_preview_test_cases.assert_not_called()
        self.api.get_all_test_cases.assert_called_once()
        self.api.store_test_cases_in_redis.assert_called_once()
        self.assertTrue(response.context["test_content_complete"])
        self.assertEqual(response.context["loaded_test_count"], 15)

    def test_shrinking_twenty_tests_to_twelve_leaves_eight_old_rows(self):
        self.cases(20)
        self.post("migrate_to_db")
        self.post("migrate_test_cases_to_db")
        self.cases(12)
        self.post("migrate_to_db")
        response = self.post("migrate_test_cases_to_db")
        self.assertNotIn("error", response.context)
        problem = Problem.objects.get(polygon_id="900001")
        self.assertEqual(problem.test_case_count, 12)
        self.assertEqual(problem.problem_test_cases.count(), 20)
        self.assertEqual(problem.problem_test_cases.filter(order__gt=12).count(), 8)

    def test_identical_titles_fail_on_unique_slug_for_second_polygon_id(self):
        self.api.get_statement_data.return_value["title"] = "Two Sum"
        self.post("migrate_to_db")
        response = self.post("migrate_to_db", "900002")
        self.assertEqual(response.status_code, 200)
        self.assertIn("UNIQUE constraint failed", response.context["error"])
        self.assertEqual(Problem.objects.filter(title="Two Sum").count(), 1)
        self.assertFalse(Problem.objects.filter(polygon_id="900002").exists())

    def test_test_case_action_keeps_260_characters_and_discards_trailing_space(self):
        data = self.cases(1)
        data[0].update(input="é" * 300 + " \n", output="x" * 300 + "\n")
        self.post("migrate_to_db")
        self.post("migrate_test_cases_to_db")
        row = ProblemTestCase.objects.get()
        self.assertEqual(row.input, "é" * 260)
        self.assertEqual(len(row.input.encode("utf-8")), 520)
        self.assertEqual(row.output, "x" * 260)
        self.assertEqual(row.description, "Case 1")
        self.assertEqual(data[0]["input"], "é" * 300 + " \n")

    def test_display_error_after_storage_write_reports_rollback_without_undo(self):
        self.post("migrate_to_db")
        external_writes = []
        self.api.migrate_to_storage.side_effect = lambda *args: external_writes.append("uploaded")
        self.api.get_problem_info.side_effect = RuntimeError("display refresh unavailable")
        response = self.post("migrate_to_azure")
        self.assertIn("all changes have been rolled back", response.context["error"])
        self.assertEqual(external_writes, ["uploaded"])


class PolygonFailureBehaviorTests(TestCase):
    def test_source_fetch_failure_is_returned_as_empty_test_pair(self):
        api = PolygonAPI()
        with patch.object(api, "_make_request", return_value=[{"index": 1}]), patch.object(
            api, "_make_plain_request", side_effect=RuntimeError("source unavailable")
        ):
            cases = api.get_all_test_cases("900001")
        self.assertEqual(cases[0]["input"], "")
        self.assertEqual(cases[0]["output"], "")


class StorageBehaviorTests(SimpleTestCase):
    def test_shrinking_upload_leaves_unreferenced_files(self):
        with TemporaryDirectory() as directory, self.settings(BASE_DIR=Path(directory)):
            store = LocalStore()
            cases = [{"input": str(i), "output": str(i)} for i in range(20)]
            upload_pairs(store, 1, cases)
            upload_pairs(store, 1, cases[:12])
            folder = Path(directory) / ".local-storage/test_cases/1"
            self.assertEqual(len(list(folder.iterdir())), 40)
            self.assertTrue((folder / "20.a").exists())

    def test_empty_pair_is_accepted_by_storage_validation(self):
        with TemporaryDirectory() as directory, self.settings(BASE_DIR=Path(directory)):
            store = LocalStore()
            upload_pairs(store, 1, [{"input": "", "output": ""}])
            folder = Path(directory) / ".local-storage/test_cases/1"
            self.assertEqual((folder / "01").read_bytes(), b"")
            self.assertEqual((folder / "01.a").read_bytes(), b"")


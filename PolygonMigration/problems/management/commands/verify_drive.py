import hashlib

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from problems.drive_storage import GoogleDriveStore


class Command(BaseCommand):
    help = "Download Drive test-case files and compare bytes against the local migration"

    def add_arguments(self, parser):
        parser.add_argument("problem_id", type=int)

    def handle(self, *args, **options):
        problem_id = options["problem_id"]
        root = settings.BASE_DIR / ".local-storage"
        local = root / "test_cases" / str(problem_id)
        files = sorted(p for p in local.glob("*") if p.is_file())
        if not files:
            raise CommandError("No local reference files. Run the local migration first")
        store = GoogleDriveStore()
        for path in files:
            key = path.relative_to(root).as_posix()
            actual = store.read(key)
            expected = path.read_bytes()
            if actual != expected:
                raise CommandError("Read-back mismatch for " + key)
            self.stdout.write(key + " SHA256 " + hashlib.sha256(actual).hexdigest())
        self.stdout.write(self.style.SUCCESS(f"Verified {len(files)} cloud files byte for byte"))

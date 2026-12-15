from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from problems.drive_storage import SCOPES


class Command(BaseCommand):
    help = "Authorize this application to use a dedicated Google Drive folder"

    def add_arguments(self, parser):
        parser.add_argument("--no-browser", action="store_true")

    def handle(self, *args, **options):
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
        from problems.drive_storage import drive_credentials

        token = Path(settings.GOOGLE_DRIVE_TOKEN_FILE)
        if token.is_file():
            credentials = drive_credentials()
        else:
            client_file = Path(settings.GOOGLE_DRIVE_CREDENTIALS_FILE)
            if not client_file.is_file():
                raise CommandError("Save the Desktop OAuth client JSON at " + str(client_file))
            flow = InstalledAppFlow.from_client_secrets_file(str(client_file), SCOPES)
            credentials = flow.run_local_server(host="localhost", port=0,
                                                open_browser=not options["no_browser"],
                                                timeout_seconds=600)
            token.parent.mkdir(parents=True, exist_ok=True)
            token.write_text(credentials.to_json(), encoding="utf-8")

        # The app creates its own folder so drive.file can access it.
        service = build("drive", "v3", credentials=credentials, cache_discovery=False)
        folder_id = settings.GOOGLE_DRIVE_FOLDER_ID
        if folder_id == "root":
            folder = service.files().create(body={
                "name": "Polygon Migration Tool",
                "mimeType": "application/vnd.google-apps.folder",
            }, fields="id").execute()
            folder_id = folder["id"]
            env = settings.BASE_DIR / ".env"
            lines = [line for line in env.read_text(encoding="utf-8").splitlines()
                     if not line.startswith(("GOOGLE_DRIVE_FOLDER_ID=", "STORAGE_PROVIDER="))]
            lines += ["GOOGLE_DRIVE_FOLDER_ID=" + folder_id, "STORAGE_PROVIDER=gdrive"]
            env.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.stdout.write(self.style.SUCCESS("Drive ready. Restart Django."))
        self.stdout.write("https://drive.google.com/drive/folders/" + folder_id)

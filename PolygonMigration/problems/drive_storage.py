import io
from pathlib import PurePosixPath, Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

SCOPES = ["https://www.googleapis.com/auth/drive.file"]


def drive_credentials():
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request

    token = Path(settings.GOOGLE_DRIVE_TOKEN_FILE)
    if not token.is_file():
        raise ImproperlyConfigured("Run python manage.py authorize_drive first")
    credentials = Credentials.from_authorized_user_file(str(token), SCOPES)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        token.write_text(credentials.to_json(), encoding="utf-8")
    if not credentials.valid:
        raise ImproperlyConfigured("Google authorization expired. Run authorize_drive again")
    return credentials


class GoogleDriveStore:
    def __init__(self, service=None):
        if service is None:
            from googleapiclient.discovery import build
            service = build("drive", "v3", credentials=drive_credentials(), cache_discovery=False)
        self.files = service.files()
        self.root = settings.GOOGLE_DRIVE_FOLDER_ID
        self.folders = {}

    @staticmethod
    def _quoted(value):
        return value.replace("\\", "\\\\").replace("'", "\\'")

    def _find(self, parent, name, folder=False):
        query = (f"'{self._quoted(parent)}' in parents and "
                 f"name = '{self._quoted(name)}' and trashed = false")
        if folder:
            query += " and mimeType = 'application/vnd.google-apps.folder'"
        else:
            query += " and mimeType != 'application/vnd.google-apps.folder'"
        matches = self.files.list(q=query, fields="files(id)", pageSize=2,
                                  supportsAllDrives=True,
                                  includeItemsFromAllDrives=True).execute().get("files", [])
        if len(matches) > 1:
            raise ValueError(f"Duplicate Drive items for {name}. Select a dedicated app folder")
        return matches[0]["id"] if matches else None

    def _parent(self, parts):
        parent = self.root
        for name in parts:
            cache_key = (parent, name)
            if cache_key not in self.folders:
                folder_id = self._find(parent, name, folder=True)
                if not folder_id:
                    folder_id = self.files.create(body={
                        "name": name, "parents": [parent],
                        "mimeType": "application/vnd.google-apps.folder",
                    }, fields="id", supportsAllDrives=True).execute()["id"]
                self.folders[cache_key] = folder_id
            parent = self.folders[cache_key]
        return parent

    def _parts(self, key):
        parts = PurePosixPath(key).parts
        if (len(parts) != 3 or parts[0] != "test_cases" or
                not parts[1].isdigit() or any(p in (".", "..") for p in parts)):
            raise ValueError("Expected test_cases/{problem_id}/{filename}")
        return parts

    def put(self, key, data):
        from googleapiclient.http import MediaIoBaseUpload

        parts = self._parts(key)
        parent = self._parent(parts[:-1])
        file_id = self._find(parent, parts[-1])
        media = MediaIoBaseUpload(io.BytesIO(data), mimetype="application/octet-stream",
                                 resumable=True)
        if file_id:
            self.files.update(fileId=file_id, media_body=media,
                              supportsAllDrives=True).execute()
        else:
            self.files.create(body={"name": parts[-1], "parents": [parent]},
                              media_body=media, fields="id", supportsAllDrives=True).execute()

    def read(self, key):
        parts = self._parts(key)
        parent = self.root
        for folder in parts[:-1]:
            parent = self._find(parent, folder, folder=True)
            if not parent:
                raise FileNotFoundError(key)
        file_id = self._find(parent, parts[-1])
        if not file_id:
            raise FileNotFoundError(key)
        return self.files.get_media(fileId=file_id, supportsAllDrives=True).execute()

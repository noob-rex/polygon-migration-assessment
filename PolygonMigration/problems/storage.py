from typing import Protocol

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage


class ObjectStore(Protocol):
    def put(self, key: str, data: bytes) -> None: ...


class LocalStore:
    def __init__(self):
        self.files = FileSystemStorage(
            location=settings.BASE_DIR / ".local-storage", allow_overwrite=True
        )

    def put(self, key, data):
        self.files.save(key, ContentFile(data))


class AzureStore:
    def __init__(self):
        from azure.storage.blob import BlobServiceClient
        from azure.identity import UsernamePasswordCredential

        if not settings.AZURE_CONTAINER_NAME:
            raise ImproperlyConfigured("Set AZURE_CONTAINER_NAME in .env")
        if settings.AZURE_STORAGE_CONNECTION_STRING:
            client = BlobServiceClient.from_connection_string(
                settings.AZURE_STORAGE_CONNECTION_STRING
            )
        else:
            credential = UsernamePasswordCredential(
                tenant_id=settings.AZURE_TENANT_ID,
                client_id=settings.AZURE_CLIENT_ID,
                username=settings.AZURE_USERNAME,
                password=settings.AZURE_PASSWORD,
            )
            client = BlobServiceClient(settings.AZURE_STORAGE_ACCOUNT_URL, credential)
        self.container = client.get_container_client(settings.AZURE_CONTAINER_NAME)

    def put(self, key, data):
        self.container.upload_blob(name=key, data=data, overwrite=True)


def get_store() -> ObjectStore:
    if settings.STORAGE_PROVIDER == "gdrive":
        from .drive_storage import GoogleDriveStore
        return GoogleDriveStore()
    if settings.STORAGE_PROVIDER == "azure":
        return AzureStore()
    if settings.STORAGE_PROVIDER == "local":
        return LocalStore()
    raise ImproperlyConfigured("Use STORAGE_PROVIDER=azure, gdrive or local")


def upload_pairs(store: ObjectStore, problem_id, cases):
    if not cases or any(
        not isinstance(case.get(field), str)
        for case in cases for field in ("input", "output")
    ):
        raise ValueError("Expected complete input/output pairs")
    for number, case in enumerate(cases, 1):
        key = f"test_cases/{int(problem_id)}/{number:02d}"
        store.put(key, case["input"].encode("utf-8"))
        store.put(key + ".a", case["output"].encode("utf-8"))

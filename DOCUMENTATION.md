# Polygon Migration Tool documentation

> AI-assisted review draft. The assessment requires the candidate to write documentation personally. Review the code, try every flow and write the submission in your own words. These notes do not establish that the candidate personally performed the checks.

## Scope and environment

This document describes the application including repository cleanup and the direct-statement performance update. Paths are relative to the repository root.

The application uses Django 5.2.3 and server-rendered HTML. Staff users fetch Polygon problems, save metadata and test previews in a database, and upload complete input/output files to storage. The verified environment uses Python 3.12, SQLite, Django's default process-local cache and Google Drive. PostgreSQL, Redis and Azure remain supported configuration paths, but were not exercised live.

LOCAL_DEMO controls the database and cache. STORAGE_PROVIDER independently selects local, azure or gdrive. Local mode can therefore use SQLite and Google Drive together.

An earlier live run migrated Polygon example 69927, A+B, to database problem 1 with easy difficulty and the tags math and implementation. It created 12 ProblemTestCase records and three SampleTestCase records. All 12 input/output pairs were uploaded to Drive, and all 24 downloaded files matched the local reference bytes.

## Code map

| Area | Source |
| --- | --- |
| Environment, database, middleware and authentication configuration | PolygonMigration/PolygonMigration/settings.py |
| Root routing | PolygonMigration/PolygonMigration/urls.py |
| Login and email authentication | PolygonMigration/users/views.py and users/backends.py |
| Shared fetch and migration handler | PolygonMigration/problems/views.py, index |
| Statement mapping | PolygonMigration/problems/polygon_api.py, get_statement_data |
| Forms, tags, previews and loading overlay | PolygonMigration/problems/templates/problems/index.html |
| Polygon requests, statements, cache and checkers | PolygonMigration/problems/polygon_api.py, PolygonAPI |
| Problem, tag and test tables | PolygonMigration/problems/models.py |
| Storage interface and adapter factory | PolygonMigration/problems/storage.py |
| Drive credentials, folder creation, upload/update and read-back | PolygonMigration/problems/drive_storage.py |
| Drive setup and verification commands | PolygonMigration/problems/management/commands |
| Other backend areas | users defines the custom User, contents defines Topic, and app admin modules register their models |

## Setup

From PowerShell in the repository root, create a virtual environment and configure the application.

~~~powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirement.txt
Copy-Item PolygonMigration\.env.example PolygonMigration\.env
~~~

Use your own secrets in PolygonMigration/.env. A minimal local configuration is shown below.

~~~dotenv
SECRET_KEY=replace-with-a-random-django-secret
DEBUG=False
ALLOWED_HOSTS=localhost,127.0.0.1
POLYGON_API_KEY=replace-with-your-key
POLYGON_API_SECRET=replace-with-your-secret
LOCAL_DEMO=True
STORAGE_PROVIDER=local
~~~

Polygon credentials are required at startup. LOCAL_DEMO=True selects demo.sqlite3 beside manage.py and the process-local cache. Restarting the server clears cached tests. Local files are written under PolygonMigration/.local-storage.

With LOCAL_DEMO=False, configure DB_NAME, DB_USER, DB_PASSWORD, DB_HOST and DB_PORT for PostgreSQL, plus REDIS_HOST, REDIS_PORT, REDIS_PASSWORD and REDIS_SSL. The supplied .env.example lists these values.

~~~powershell
Set-Location PolygonMigration
..\.venv\Scripts\python.exe manage.py migrate
..\.venv\Scripts\python.exe manage.py createsuperuser
..\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
~~~

The custom superuser command asks for email, username and profile information. Use the account you create at http://127.0.0.1:8000/users/login/. The added problems migration 0002 supplies notes and genie_chat, which were missing from the starter schema.

## Routes and action fields

| Request | Handler and purpose |
| --- | --- |
| GET or POST /users/login/ | users.views.login_view displays or processes staff login |
| /users/logout/ | users.views.logout_view clears the session |
| GET / | problems.views.index displays the migration page |
| POST / | The same index handler selects an action from submitted fields |
| /admin/ | Django admin exposes the registered database models |

The migration view uses user_passes_test to require an authenticated staff account. All browser POST forms include csrfmiddlewaretoken. These flows return rendered HTML, rather than JSON API responses.

## Flow 1 — Login

The user enters email and password in users/templates/users/login.html and clicks Login. The form submits email, password and the CSRF token to POST /users/login/.

login_view calls authenticate. The configured EmailBackend queries users.User by email, checks the password hash and uses user_can_authenticate to check eligibility. Django's standard ModelBackend is also configured.

For an authenticated staff user, login_view calls login and redirects to problems:index at /. Django persists session information and returns the session cookie. Invalid credentials or missing staff access produce an error message on the login page. No Polygon or cloud API is called.

The handler explicitly logs out an existing authenticated user when the login endpoint is visited.

## Flow 2 — Fetch a Polygon problem

The user enters problem_id and clicks Fetch Problem. fetchForm submits the ID and CSRF token to POST / without a migration flag.

index loads tags and checks whether the problem already exists by polygon_id. For an existing problem it also attempts problem.updateWorkingCopy and retrieves the main or fallback solution using problem.solutions and problem.viewSolution.

The shared fetch sequence runs inside transaction.atomic.

1. get_problem_info calls problem.info for limits and metadata.
2. get_statement_data calls problem.statements and selects its English statement. This avoids downloading the full multi-megabyte problem package.
3. The structured statement fields are mapped directly to title, legend, input/output specifications, notes and tutorial/editorial. A missing English statement or invalid field produces a clear error.
4. The initial fetch calls problem.tests and lists metadata for every case. It does not wait for input/output files. Load sample content requests at most three sample pairs; Load all test content requests every pair. Both are explicit POST actions on the same page.
5. Only complete full-content fetches are cached for 30 minutes. A metadata/sample preview is never stored as a complete migration snapshot. Local mode uses polygon:{polygon_id}; Redis uses count and per-case keys. Existing complete cached data can be reused.
6. The handler retrieves checker information and the count and renders fetched_problem. The page states how many test contents are loaded. Unloaded rows display Not loaded; loaded rows have 50-character previews and full-content controls where needed.

The user first sees metadata, statement sections and the full test list. Sample or full test contents can then be loaded explicitly. For a newly fetched problem, the main solution is obtained after database migration. An already saved problem can show it during fetch.

Fetch creates no Problem or test records, although it writes cache data. The updateWorkingCopy call for an existing problem also means the flow is not entirely read-only against Polygon.

The current template escapes the returned statement strings and applies linebreaksbr. LaTeX remains text rather than being typeset. Constraints are initialized to an empty string, while tutorial content is mapped to editorial.

## Flow 3 — Migrate the problem to the database

The user selects difficulty and tags, then clicks Create/Update problem in Database. JavaScript copies difficulty into a hidden field and serializes tags as repeated tags values.

The form submits problem_id, migrate_to_db=1, difficulty, tags and the CSRF token to POST /. The backend additionally supports new_tag, while the current picker normally submits new names through tags.

index repeats the shared fetch sequence, obtaining complete test contents for migration and using a complete cached snapshot when available. It requires a nonempty difficulty and creates or updates Problem by polygon_id. It derives slug with slugify(title). Both polygon_id and slug have unique database constraints.

The saved fields include title, difficulty, statement sections, limits, checker type, reported count and notes. Constraints receive the empty value prepared by the view, and editorial receives the statement tutorial. The handler clears existing tag relationships, creates missing ProblemTag rows and attaches the submitted tags.

It then selects cases with is_sample=True and creates or updates SampleTestCase rows by position. Sample input/output strings have trailing whitespace stripped, and empty pairs are skipped. Surplus old sample rows are not deleted.

Finally, it looks for a solution tagged MA, falls back to the first solution and requests its source with problem.viewSolution. The user sees a created/updated message, database ID, tags, difficulty and available source code. That solution is held in the response context and is not saved as a separate solution record.

This action saves metadata and samples. The general ProblemTestCase table and cloud files are handled by separate actions. The demo uses two tags, although the backend does not enforce a minimum tag count.

## Flow 4 — Migrate test cases to the database

The current button is labelled Migrate Test Description to Database. This corresponds to the assessment's Migrate Test Cases to DB action.

The form sends problem_id, migrate_test_cases_to_db=1 and the CSRF token to POST /. The browser disables it until a database problem exists, and the backend checks that prerequisite as well.

After the shared fetch sequence, index reads cached tests or refetches them. It loads ProblemTestCase rows ordered by order and loops through all source cases, including samples.

For each case, it strips trailing whitespace. When both input and output remain nonempty, it stores their first 260 Python characters, plus description, is_sample and sequential order. Existing rows are updated by position and new rows are appended. Extra old rows are not removed.

The user receives a success message about test-case descriptions. The displayed full previews come from fetched source data, so they do not prove that the database contains the entire text.

## Flow 5 — Upload test files to Google Drive

The user clicks Migrate Test Cases to Gdrive Storage after saving the problem. The form sends problem_id, migrate_to_azure=1 and the CSRF token to POST /. The historical action-field name is retained for every provider.

index finds the Problem and calls PolygonAPI.migrate_to_storage with the Polygon ID and database ID. The method calls get_store, obtains full cached or freshly fetched cases and passes them to upload_pairs. It does not reconstruct files from shortened ProblemTestCase values.

upload_pairs checks that the nonempty list contains string input/output values, encodes each complete string as UTF-8 and writes a pair per enumerated position.

~~~text
test_cases/{database_problem_id}/{number:02d}
test_cases/{database_problem_id}/{number:02d}.a
~~~

The demonstrated first pair is test_cases/1/01 and test_cases/1/01.a. Numbers have a minimum width of two digits and follow list position, not necessarily the original Polygon test index.

GoogleDriveStore creates nested folders under the configured app folder, searches for each filename and creates or updates it using a resumable upload. Duplicate matching items raise an error. Shorter uploads leave surplus old filenames in place.

The client also checks for a custom checker, fetches its source and attempts compilation with g++. It writes the resulting platform-specific binary or source fallback through the same storage interface. This custom-checker path was not verified live with the A+B demonstration.

After upload, index performs another shared display refresh. Success produces the provider message. A later exception can produce the generic rollback message even though external files have already been written. The application has no durable migration-job or artifact-manifest table.

## External integrations

### Polygon API

The base URL is https://polygon.codeforces.com/api/. _generate_api_sig adds apiKey and time, sorts and URL-encodes the parameters, prefixes a random six-character value and appends the secret for SHA-512 hashing. apiSig is the prefix plus digest. The secret is not sent as a separate request field. Requests share a session within an API instance to reuse connections. The connection timeout is five seconds and the read timeout is 20 seconds. The view closes the session after processing.

| Method | Purpose |
| --- | --- |
| problem.info | Limits and metadata |
| problem.statements | Retrieve English statement fields directly |
| problem.tests | Test metadata and reported count |
| problem.testInput and problem.testAnswer | Complete input/output text per source index |
| problem.checker | Standard or custom checker identity |
| problem.solutions and problem.viewSolution | Main or fallback solution source |
| problem.updateWorkingCopy | Attempted for an already saved problem |
| problem.viewFile | Custom checker source, with source/resource fallbacks |

Statement text now comes from problem.statements. The unused ZIP downloader, HTML parser and lxml dependency were removed. Successful read responses are memoized only within one PolygonAPI instance/browser action, and working-copy updates invalidate that memo. New actions still check the source again.

JSON responses with status FAILED raise errors. Plain-text endpoints bypass JSON status parsing. Several helpers turn failures into empty values, which limits callers' ability to distinguish missing content from a failed request.

### Google Drive authorization

Follow Google's [Python setup guide](https://developers.google.com/workspace/drive/api/quickstart/python). Enable Drive API, configure an External testing audience, add your account as a test user and create a Desktop OAuth client.

Save the downloaded JSON as PolygonMigration/.local-google-client.json. Defaults for client and token paths are Git-ignored local files. GOOGLE_DRIVE_CREDENTIALS_FILE and GOOGLE_DRIVE_TOKEN_FILE can override them. The integration requests drive.file and creates a dedicated Polygon Migration Tool folder.

From the directory containing manage.py, run the following command and complete Google consent.

~~~powershell
..\.venv\Scripts\python.exe manage.py authorize_drive
# To choose the browser yourself
..\.venv\Scripts\python.exe manage.py authorize_drive --no-browser
~~~

The command listens on a temporary localhost port for up to 600 seconds. It saves the token, creates the app folder on first setup, writes GOOGLE_DRIVE_FOLDER_ID and STORAGE_PROVIDER=gdrive to .env and prints the folder URL. Restart Django after configuration changes.

Do not commit .env, OAuth JSON, tokens or the local password.

### Cloud verification

First run the storage action with STORAGE_PROVIDER=local to obtain reference files. Switch to Google Drive, restart Django and repeat the storage action. Then run verify_drive with the database ID shown on the page.

~~~powershell
..\.venv\Scripts\python.exe manage.py verify_drive 1
~~~

The command downloads every corresponding reference file, compares bytes and prints SHA-256 values. Missing or different files fail verification. It does not detect extra cloud files absent from the local reference or prove that an earlier reference is the latest Polygon revision.

The earlier live run returned “Verified 24 cloud files byte for byte.” It verified A+B, not custom checker binaries or the four edge cases.

### Alternative adapters

STORAGE_PROVIDER=azure selects AzureStore. Configure AZURE_CONTAINER_NAME and either AZURE_STORAGE_CONNECTION_STRING or the starter account URL and identity fields. The container must exist. The adapter uses overwrite-enabled blob uploads.

STORAGE_PROVIDER=local writes under .local-storage and is useful for reference files and offline tests. A local migration is not evidence of a real cloud upload.

Adapters implement ObjectStore.put(key, data). Provider selection and authentication are separated from the common upload loop.

## Test evidence and remaining requirements

~~~powershell
..\.venv\Scripts\python.exe manage.py test problems
..\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
~~~

The updated suite has 25 passing tests and no pending model changes. Six storage tests cover local bytes, mocked Azure uploads, mocked Drive creation/update/read-back and upload failures. Ten behavior tests cover the assigned edge cases, source-fetch failure, misleading rollback, stale files and the separation of previews from full migration snapshots. Nine statement/request tests cover field mapping, validation, bounded sample loading, metadata-only fetches, duplicate-read suppression and mutation invalidation.

Behavior tests use an isolated database and controlled fixtures, without contacting Polygon or Drive. They characterize current behavior, including defects. The earlier live A+B and Drive checks are separate evidence.

The candidate must still personally read the code, exercise the flows, review and rewrite the drafts, provide independent issue analysis, record the requested face-and-voice demo and state actual time spent and blockers. The repository was made public at the user's request despite the brief's private-repository requirement. The last collaborator check showed an invitation pending for nalinabrol.


## Fast initial previews

The live metadata-only page for Polygon 69943, Less or Equal, was measured at 3.66 seconds. It lists all 36 tests with no test-file downloads. Loading its two sample pairs separately took 7.66 seconds. Full test-content loading and migration still transfer all required files and can take longer depending on their size and the source connection. The initial preview is deliberately not represented as a complete test download.

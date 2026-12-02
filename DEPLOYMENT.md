# Deploy the existing Python dashboard

This package is ready for deployment preparation; adding these files does not
deploy or change an existing public service. Identify the original hosting
service and its source repository before choosing its deployment settings.
Update that service to retain its existing URL.

## Python service settings

- Build: `pip install -r requirements.txt`
- Start: `python app.py`
- Working directory: the directory containing this dashboard's `app.py`.
- Health check: `/`.
- Environment: `HOST=0.0.0.0`; use the host's assigned `PORT`.
- Set `PUBLIC_ORIGIN` to the exact public HTTPS origin, without a path.
- Set `OPENAI_API_KEY` using the host's secret/environment settings, never in
  source code or browser JavaScript.
- Set `RUBRIC_DB_PATH` to a writable path on persistent storage. A path alone
  does not make storage persistent; the hosting platform must mount a volume.
- Run one application instance. Sessions and AI usage limits are process-local;
  this version does not support multiple instances sharing session state.

## Container alternative

The Dockerfile packages the Python backend, file readers, grading engine and
frontend together. It runs as user 10001 and defaults to port 7862. Set the same
environment variables above and mount persistent storage at `/data`, writable
by user 10001. Override `PORT` if the platform requires another port.

The image intentionally excludes the local database and credentials. Without a
restored database, its first start creates fictional demonstration records.
The container image has not been built or tested as part of this preparation.

## Accounts and existing data

The current interface is a demonstration with one teacher and four fixed
student accounts. All visitors using the same demo account share that account's
records. Do not present it as individual enrollment for real students.

`DEMO_PASSWORD` is used only when creating accounts in a new database. Changing
it does not change existing passwords. Choose it before the first initialization
and do not import a database with the known default password into a restricted
service without changing its accounts.

For a public classroom demonstration, use fictional work and keep the demo
label. Independent student accounts require a separate enrollment/authentication
change before collecting real student records.

Back up any existing database using SQLite's backup API before replacing files.
The old Gradio interface and this dashboard have different application/storage
structures; do not assume an old deployment already has this SQLite database.
Never overwrite an existing database with the demo database from a workstation.

## Release verification

Before switching the original service, record its current source revision and
settings for rollback. Verify the deployed service over HTTPS: teacher/student
login, assignment creation, student submission, AI draft generation, teacher
publication, student-visible feedback and correction history. Exercise an AI
draft with fictional work and check scores, evidence and error handling; local
workflow tests do not establish live model quality.

Restart the service and confirm saved work persists. Expect users to sign in
again after restart. Confirm the original URL serves the new version and keep
the old source revision available for rollback.

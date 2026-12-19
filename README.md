# Weather App (Django)

Django weather app (live on Render + a Vercel frontend). Run locally: `pip install -r requirements.txt`, then `cd mysite && python manage.py migrate && python manage.py runserver`. Live weather needs an `OPENWEATHER_API_KEY` env var.

Note (2026-12-19): venv artefacts (`Scripts/`, `pyvenv.cfg`) and `mysite/db.sqlite3` are kept in the repo per Linn's instruction not to delete anything; `.gitignore` now covers them so new copies are not committed.

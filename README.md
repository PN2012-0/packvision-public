# PackVision online

Render settings:

| Setting | Value |
| --- | --- |
| Language | Python 3 |
| Build Command | `pip install --require-hashes -r requirements.txt` |
| Start Command | `uvicorn backend.api.online:create_online_app --factory --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/api/health` |
| `PYTHON_VERSION` | `3.12.11` |
| `GOOGLE_CLIENT_ID` | Optional. The client ID from Google, for signing in |
| `DATABASE_URL` | Optional. The address of a Postgres database, for accounts. It contains a password: enter it only in Render |

Run only one instance: the working copies live in that instance's temporary folder.

## Where data is kept

- **Without signing in:** the lasting copy is in the visitor's own browser. The website has a temporary copy to calculate with, and gets the data back from the browser after a restart.
- **Signed in with Google:** in the Postgres database. People can delete their account and its data from the menu.
- Without both `GOOGLE_CLIENT_ID` and `DATABASE_URL` there is no sign-in button, and everything else works.

## Search engines

`frontend/robots.txt`, `frontend/sitemap.xml` and the page headers contain the address https://packvision.onrender.com. Change it there if the website moves.

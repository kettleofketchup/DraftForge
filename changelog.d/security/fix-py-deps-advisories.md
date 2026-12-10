- Updated backend Python dependencies with published security fixes, including Django
  5.2.19, Django REST framework 3.18.3, social-auth-core 7.3 / social-auth-app-django 8.2,
  cryptography 50, Pillow 13, Twisted 26.10, Daphne 4.2.3, aiohttp, urllib3, requests,
  PyJWT and oauthlib 4. `pip-audit` on `poetry.lock` drops from 237 advisories across
  35 packages to none.
- Discord login now starts at `/login/discord/launch/`, which hands the browser a
  CSRF-protected form for the POST-only `/login/discord/`, closing the login CSRF that
  a plain GET start allowed.
- The backend image installs Poetry 2.5.2 instead of 2.1.2, dropping its vulnerable
  bundled dulwich and virtualenv.

"""Clear the access password (lockout recovery): `python -m whisper_app.reset_password`.

Run it inside the app container (`make reset-password`). It writes `""`, which means an explicit "off" and
also wins over an `APP_PASSWORD` env seed on later boots. The rest of the data is untouched.
"""
import sys

from .config import Settings
from .db import Database


def main() -> int:
    settings = Settings()
    db = Database(settings.db_path)
    try:
        db.set_setting("access_password", "")
    finally:
        db.close()
    print("access password cleared; the app is open again (set a new one in Settings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

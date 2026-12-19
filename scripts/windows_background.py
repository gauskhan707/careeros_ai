"""Local sign-in entry point. No installs, migrations or shell policy changes."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT / "backend"))
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")
    from careeros.config import get_settings
    from careeros.db.base import get_session_factory
    from careeros.services.profile_service import get_or_create_active_profile

    settings = get_settings()
    if settings.careeros_host != "127.0.0.1" or not settings.careeros_dry_run_default:
        raise SystemExit("Background operation requires loopback and dry-run defaults.")
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("Run the normal launcher to build the dashboard first.")
    # A launch flag must never override an explicit pause or a backup restore.
    settings.careeros_scheduler_enabled = False
    settings.careeros_incremental_enabled = True
    if sys.argv[1:] == ["--enable"]:
        with get_session_factory()() as db:
            pref = get_or_create_active_profile(db).preferences
            if not pref or not pref.dry_run_default:
                raise SystemExit("Enable dry-run before scheduling.")
            pref.scheduler_enabled = True
            db.commit()
        return
    if len(sys.argv) != 1:
        raise SystemExit("Unknown option")

    import uvicorn

    log = RotatingFileHandler(settings.data_dir / "background.log", maxBytes=500_000,
                              backupCount=2, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[log],
                        format="%(asctime)s %(levelname)s %(message)s")
    # Reserve loopback before any startup recovery, even if a manual instance is running.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            listener.bind(("127.0.0.1", settings.careeros_port))
        except OSError:
            logging.warning("Loopback port unavailable. No second instance started.")
            raise SystemExit(2) from None
        config = uvicorn.Config("careeros.main:app", host="127.0.0.1",
                                port=settings.careeros_port, access_log=False,
                                log_config=None, proxy_headers=False)
        uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    main()

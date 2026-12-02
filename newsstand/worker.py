"""Hintergrund-Prozess: prüft alle Quellen regelmäßig und auf Knopfdruck."""
import logging
import os
import time
from datetime import datetime, timezone

from . import db, fetcher

INTERVAL_HOURS = float(os.environ.get("CHECK_INTERVAL_HOURS", "6"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("newsstand")


def due(con):
    if db.get_meta(con, "check_requested"):
        return True
    last = db.get_meta(con, "last_run")
    if not last:
        return True
    age = datetime.now(timezone.utc) - datetime.fromisoformat(last)
    return age.total_seconds() >= INTERVAL_HOURS * 3600


def main():
    log.info("Newsstand-Worker läuft (alle %s Stunden)", INTERVAL_HOURS)
    while True:
        con = db.connect()
        try:
            if due(con):
                db.set_meta(con, "running", db.now())
                n = fetcher.check_all(con)
                fetcher.prune_images(con)
                log.info("Prüflauf fertig: %s neue Beiträge", n)
                db.set_meta(con, "check_requested", "")
                db.set_meta(con, "running", "")
        except Exception:
            log.exception("Prüflauf abgebrochen")
            db.set_meta(con, "running", "")
            db.set_meta(con, "check_requested", "")
        finally:
            con.close()
        time.sleep(15)


if __name__ == "__main__":
    main()

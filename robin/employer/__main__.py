"""Start the employer room: python -m robin.employer"""
import argparse
import os
import threading
import time
from pathlib import Path

from waitress import serve

from robin.employer.app import create_employer_app, provision, purge
from robin.interview.room import PCM_LIMIT


def main():
    parser = argparse.ArgumentParser(prog="python -m robin.employer")
    parser.add_argument("--reviewer", nargs=2, metavar=("COMPANY", "NAME"))
    args = parser.parse_args()
    root = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local/share")) / "avatar-employer"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    database = root / "hiring.sqlite3"
    app = create_employer_app(database)
    if args.reviewer:
        print(provision(database, *args.reviewer))
    else:
        port = int(os.getenv("EMPLOYER_PORT", "8766"))
        print(f"The employer room is ready at http://127.0.0.2:{port}", flush=True)

        def clean_expired():
            while True:
                time.sleep(60)
                purge(database)
        threading.Thread(target=clean_expired, daemon=True).start()
        serve(app, host="127.0.0.2", port=port, threads=6,
              max_request_body_size=PCM_LIMIT, inbuf_overflow=PCM_LIMIT + 1)


if __name__ == "__main__":
    main()

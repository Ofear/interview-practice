"""Start the app: python -m robin"""
import errno
import os
import signal

from waitress import serve

from robin.app import create_app
from robin.interview.room import PCM_LIMIT


def main():
    def shutdown(_signal, _frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, shutdown)
    port = int(os.getenv("INTERVIEW_PORT", "8765"))
    print(f"Interview practice is ready at http://127.0.0.1:{port}", flush=True)
    app = create_app()
    try:
        serve(app, host="127.0.0.1", port=port, threads=12, max_request_body_size=PCM_LIMIT,
              inbuf_overflow=PCM_LIMIT + 1)
    except OSError as error:
        if error.errno != errno.EADDRINUSE:
            raise
        raise SystemExit(f"Port {port} is in use. Set INTERVIEW_PORT to another number.") from None
    finally:
        app.extensions["room_coach"].close()
        app.extensions["talk_coach"].close()


if __name__ == "__main__":
    main()

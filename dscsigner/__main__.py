"""Entry point.

`--worker` runs the isolated token worker (reads one JSON job on stdin).
Anything else starts the app.
"""

import sys


def main():
    if "--worker" in sys.argv[1:]:
        from dscsigner.worker import main as worker_main

        worker_main()
        return
    from dscsigner.app import main as app_main

    app_main(sys.argv[1:])


if __name__ == "__main__":
    main()

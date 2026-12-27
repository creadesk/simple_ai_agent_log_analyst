import os
import signal
import subprocess
import sys
import time


os.makedirs("/app/logs", exist_ok=True)
os.makedirs("/data/objects", exist_ok=True)

subprocess.run(
    [sys.executable, "manage.py", "migrate", "--noinput"],
    cwd="/app", check=True,
)
subprocess.run(
    [sys.executable, "manage.py", "bootstrap_superuser"],
    cwd="/app", check=True,
)
os.environ.pop("DJANGO_SUPERUSER_USERNAME", None)
os.environ.pop("DJANGO_SUPERUSER_PASSWORD", None)

children = []
shutdown_requested = False


def request_shutdown(_signum, _frame):
    global shutdown_requested
    shutdown_requested = True


signal.signal(signal.SIGTERM, request_shutdown)
signal.signal(signal.SIGINT, request_shutdown)

children.append(("Gunicorn", subprocess.Popen([
    "gunicorn", "--config", "config/gunicorn.conf.py", "config.wsgi:application",
    "--bind", "0.0.0.0:8000", "--workers", os.getenv("GUNICORN_WORKERS", "3"),
])))
children.append(("Celery", subprocess.Popen([
    "celery", "-A", "config", "worker", "--beat",
    f"--loglevel={os.getenv('CELERY_LOG_LEVEL', 'INFO')}",
    "--schedule=/app/logs/celerybeat-schedule",
])))


def stop_children():
    for _name, process in children:
        if process.poll() is None:
            process.terminate()
    for _name, process in children:
        try:
            process.wait()
        except ChildProcessError:
            pass


while True:
    if shutdown_requested:
        stop_children()
        sys.exit(0)

    for name, process in children:
        status = process.poll()
        if status is not None:
            print(f"{name} wurde unerwartet beendet (Status {status}); Container wird beendet.", file=sys.stderr, flush=True)
            stop_children()
            sys.exit(status if status != 0 else 1)
    time.sleep(0.5)

# runs the person's code in its own Android service, so it goes on outside the app
import asyncio
import os
import sys
import traceback

import certifi
from jnius import autoclass

data = os.environ["PYTHON_SERVICE_ARGUMENT"]
log = open(os.path.join(data, "run.log"), "a", encoding="utf-8", buffering=1)
sys.stdout = sys.stderr = log
sys.path.insert(0, os.path.join(data, "site-packages"))
os.environ["SSL_CERT_FILE"] = certifi.where()
os.chdir(data)

service = autoclass("org.kivy.android.PythonService").mService
power = service.getSystemService(autoclass("android.content.Context").POWER_SERVICE)
lock = power.newWakeLock(autoclass("android.os.PowerManager").PARTIAL_WAKE_LOCK, "dfpython:run")
lock.acquire()


def no_input(*args):
    raise RuntimeError("input() is not supported in this version yet")


try:
    asyncio.set_event_loop(asyncio.new_event_loop())
    with open(os.path.join(data, "_run.py"), encoding="utf-8") as f:
        code = compile(f.read(), "<code>", "exec")
    exec(code, {"__name__": "__main__", "input": no_input})
except BaseException:
    traceback.print_exc()
finally:
    log.flush()
    open(os.path.join(data, "run.done"), "w").close()
    lock.release()
    service.setAutoRestartService(False)
    service.stopSelf()
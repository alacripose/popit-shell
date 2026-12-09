"""Project-resident audit hook for hermetic checks."""
import json
import os
import sys

LOG = os.environ.get("HERMETIC_TOUCH_LOG", "")
ROOT = os.path.normcase(os.path.realpath("F:/Documents/popit-shell")).replace(chr(92), "/")
SCRATCH = (ROOT + "/runlogs/hermetic/tmp").replace(chr(92), "/")
SYSTEM_TEMP = os.environ.get("HERMETIC_SYSTEM_TEMP", "")
_writing = False


def _norm(path):
    try:
        value = os.path.normcase(os.path.realpath(os.fspath(path)))
    except (TypeError, OSError):
        return ""
    return value.replace(chr(92), "/")


def _blocked(path):
    value = _norm(path)
    if not value:
        return False
    if "/appdata/" in value:
        return True
    if SYSTEM_TEMP:
        system = _norm(SYSTEM_TEMP)
        if system and (value == system or value.startswith(system + "/")):
            return True
    if not value.startswith(SCRATCH) and "/temp/" in value:
        return True
    return False


def _hook(event, args):
    global _writing
    if _writing or not LOG:
        return
    if event not in ("open", "os.open", "os.mkdir", "os.rename", "os.remove",
                     "os.rmdir", "os.listdir", "os.scandir"):
        return
    if not args:
        return
    path = args[0]
    if isinstance(path, int):
        return
    if not _blocked(path):
        return
    _writing = True
    try:
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps({"event": event, "path": str(path), "pid": os.getpid()}) + chr(10))
    except OSError:
        pass
    finally:
        _writing = False
    os._exit(97)


sys.addaudithook(_hook)

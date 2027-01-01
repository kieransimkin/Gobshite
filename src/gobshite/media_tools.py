"""Resolve explicitly configured host media executables without invoking a shell."""
import os
from pathlib import Path
import shutil

TOOLS = {'yt-dlp': 'GOBSHITE_YT_DLP', 'ffmpeg': 'GOBSHITE_FFMPEG', 'ffprobe': 'GOBSHITE_FFPROBE'}


def resolve(name):
    setting = TOOLS[name]
    configured = os.environ.get(setting)
    if configured:
        path = Path(configured)
        if not path.is_absolute():
            raise RuntimeError('Require absolute host executable path: '+name)
    else:
        found = shutil.which(name)
        if not found:
            raise RuntimeError('Required local tool unavailable: '+name)
        return str(Path(found).resolve())  # shutil.which already checks executability.
    path = path.resolve()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RuntimeError('Required local tool unavailable: '+name)
    return str(path)


def availability():
    result = {}
    for name, setting in TOOLS.items():
        try:
            resolve(name)
            available = True
        except (OSError, RuntimeError):
            available = False
        result[name] = {'available': available, 'explicit_path': bool(os.environ.get(setting))}
    return result

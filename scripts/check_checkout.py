"""Check LF in tracked text without touching the user's Git configuration."""
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
paths = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode().split('\0')
bad = []
for name in filter(None, paths):
    p = root / name
    if p.suffix in {'.bat', '.cmd'} or not p.is_file():
        continue
    data = p.read_bytes()
    if b'\0' not in data and b'\r\n' in data:
        bad.append(name)
if bad:
    raise SystemExit('Unexpected CRLF: ' + ', '.join(bad))
print('Checkout line endings OK')

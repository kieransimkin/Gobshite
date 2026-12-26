"""Owned scratch directories, never clean the supplied parent or shared temp."""
import os
from pathlib import Path
import tempfile
import pytest

@pytest.fixture
def owned_tmp():
    parent = os.environ.get('GOBSHITE_TEMP_ROOT')
    if parent is None:
        parent = os.environ.get('LOCALAPPDATA') if os.name == 'nt' else None
    if parent:
        parent = Path(parent) / 'Gobshite-tests'
        parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='gobshite-', dir=parent) as folder:
        yield Path(folder).resolve()

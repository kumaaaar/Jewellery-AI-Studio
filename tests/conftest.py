import io
import os
import sys
import tempfile
from pathlib import Path

os.environ["DATA_DIR"] = tempfile.mkdtemp()      # before studio is imported
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from PIL import Image


@pytest.fixture
def photo():
    b = io.BytesIO()
    Image.new("RGB", (300, 300), (200, 160, 40)).save(b, "PNG")
    return b.getvalue()

import os
import sys

# Ensure backend and repository root are on sys.path
BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(BACKEND_DIR)
for _path in (BACKEND_DIR, PROJECT_ROOT):
    if _path not in sys.path:
        sys.path.insert(0, _path)

# Vercel ASGI Handler Export (single unified app factory)
from app import app  # noqa: F401, E402

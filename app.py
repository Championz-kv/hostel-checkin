"""Entry point for Vercel. Locally, keep running the app from backend/ as before."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend"))

from main import app  # noqa: E402

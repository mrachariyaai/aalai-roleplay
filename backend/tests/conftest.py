"""Test environment: isolated DB, demo mode (no real OpenAI/Sarvam calls)."""
import os
import tempfile

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["OPENAI_API_KEY"] = ""
os.environ["SARVAM_API_KEY"] = ""
os.environ["SEED_DEMO"] = "true"
os.environ["AALAI_SECRET_KEY"] = "test-secret-key-that-is-long-enough-32b"
os.environ["LIVE_END_OF_TURN_MS"] = "80"

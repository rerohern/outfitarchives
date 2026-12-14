# pytest imports conftest.py before any test module, so this runs before `app` is imported.
# app.py reads DATABASE_URL when it configures itself, so every test run uses a throwaway
# in-memory database instead of instance/outfitarchive.db.
import os

os.environ["DATABASE_URL"] = "sqlite:///:memory:"

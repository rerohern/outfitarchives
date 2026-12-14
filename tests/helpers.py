import unittest
from contextlib import contextmanager

from urllib.parse import urlparse

from flask import template_rendered, message_flashed, url_for

from app import app
from extensions import db
from models import User, ClosetPiece, Media, Acquisition

ADMIN_PASSWORD = "testpassword"


class BaseTestCase(unittest.TestCase):
    """Fresh in-memory database + test client for every test."""

    def setUp(self):
        app.config.update(TESTING=True, WTF_CSRF_ENABLED=False)

        self.app_context = app.app_context()
        self.app_context.push()

        # safety net: never create/drop tables on the real archive
        url = db.engine.url
        if url.database != ":memory:":
            self.app_context.pop()
            raise RuntimeError(
                f"tests are pointed at {url}, not an in-memory database. "
                "make sure conftest.py sets DATABASE_URL and app.py reads it."
            )

        db.create_all()
        self.client = app.test_client()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    # ---- auth helpers ----
    def login_as_admin(self):
        if not User.query.filter_by(username="rero").first():
            user = User(username="rero")
            user.set_password(ADMIN_PASSWORD)
            db.session.add(user)
            db.session.commit()
        return self.client.post("/login", data={"username": "rero", "password": ADMIN_PASSWORD})

    def assert_redirects_to(self, response, endpoint, **values):
        """302 whose Location is url_for(endpoint). note: '/' and '/home' (and
        '/backstage' and '/admin') are aliases, so url_for may pick the alias."""
        self.assertEqual(response.status_code, 302)
        with app.test_request_context():
            expected = url_for(endpoint, **values)
        self.assertEqual(urlparse(response.headers["Location"]).path, expected)


@contextmanager
def captured_templates():
    """record every (template name, context) rendered inside the block"""
    recorded = []

    def record(sender, template, context, **extra):
        recorded.append((template.name, context))

    template_rendered.connect(record, app)
    try:
        yield recorded
    finally:
        template_rendered.disconnect(record, app)


@contextmanager
def captured_flashes():
    """record every (category, message) flashed inside the block. use this instead of
    reading the session: base.html consumes flashes whenever a page renders."""
    recorded = []

    def record(sender, message, category, **extra):
        recorded.append((category, message))

    message_flashed.connect(record, app)
    try:
        yield recorded
    finally:
        message_flashed.disconnect(record, app)


def template_names(recorded):
    return [name for name, _ in recorded]


def context_for(recorded, name):
    return next(ctx for n, ctx in recorded if n == name)


# ---- object factories ----
def make_piece(name="linen shirt", category="tops", credit_type=None, **acq_fields):
    """commit a ClosetPiece; pass credit_type to also create an Acquisition"""
    acquisition_id = None
    if credit_type:
        acq = Acquisition(credit_type=credit_type, **acq_fields)
        db.session.add(acq)
        db.session.flush()
        acquisition_id = acq.id
    piece = ClosetPiece(name=name, category=category, acquisition_id=acquisition_id)
    db.session.add(piece)
    db.session.commit()
    return piece


def make_media(piece, img_src, media_type="piece", view="front", alt_text="alt"):
    media = Media(img_src=img_src, alt_text=alt_text, media_type=media_type,
                  view=view, closet_piece_id=piece.id)
    db.session.add(media)
    db.session.commit()
    return media


def piece_form_data(**overrides):
    """a valid POST body for AddClosetPieceForm (backstage + edit)"""
    data = {
        "name": "silk scarf",
        "category": "accessories",
        "credit_type": "thrift",
        "brand": "vintage",
        "year_made": "1985",
        "store_name": "buffalo exchange",
        "store_location": "brooklyn",
        "year_acquired": "2021",
    }
    data.update(overrides)
    return data
import unittest

from sqlalchemy.exc import IntegrityError

from app import app
from extensions import db
from forms import AddClosetPieceForm
from models import ClosetPiece, Media, Acquisition, CategoryCounter
from helpers import (
    BaseTestCase, captured_templates, captured_flashes, template_names, context_for,
    make_piece, make_media, piece_form_data,
)

# Tests marked @unittest.expectedFailure describe how the app SHOULD behave but doesn't yet.
# They show up as "xfail" until you fix the bug, then pytest reports them as failures
# ("unexpected success") -- that's your cue to delete the decorator.


# ======================================================================================
# MODEL: piece codes
# ======================================================================================
class TestPieceCodes(BaseTestCase):
    def test_first_piece_in_category_gets_1(self):
        piece = make_piece(category="tops")
        self.assertEqual(piece.code, "tops_1")

    def test_codes_increment_within_a_category(self):
        first = make_piece("a", "tops")
        second = make_piece("b", "tops")
        self.assertEqual((first.code, second.code), ("tops_1", "tops_2"))

    def test_categories_count_independently(self):
        tops = make_piece("a", "tops")
        shoes = make_piece("b", "shoes")
        self.assertEqual(tops.code, "tops_1")
        self.assertEqual(shoes.code, "shoes_1")

    def test_counter_row_tracks_last_number(self):
        make_piece("a", "tops")
        make_piece("b", "tops")
        counter = CategoryCounter.query.filter_by(category="tops").one()
        self.assertEqual(counter.last_number, 2)

    def test_deleting_latest_piece_does_not_reuse_its_code(self):
        make_piece("a", "tops")
        second = make_piece("b", "tops")
        db.session.delete(second)
        db.session.commit()

        third = make_piece("c", "tops")
        self.assertEqual(third.code, "tops_3")

    def test_deleting_earlier_piece_does_not_shift_other_codes(self):
        first = make_piece("a", "tops")
        second = make_piece("b", "tops")
        db.session.delete(first)
        db.session.commit()

        self.assertEqual(second.code, "tops_2")
        self.assertEqual(make_piece("c", "tops").code, "tops_3")


# ======================================================================================
# MODEL: relationships + defaults
# ======================================================================================
class TestClosetPieceRelationships(BaseTestCase):
    def test_deaccessioned_defaults_to_false(self):
        piece = make_piece()
        self.assertFalse(piece.deaccessioned)

    def test_piece_links_to_acquisition_both_ways(self):
        piece = make_piece(credit_type="thrift", store_name="goodwill", year_acquired=2020)

        self.assertEqual(piece.acquisition.store_name, "goodwill")
        self.assertEqual(piece.acquisition.closet_pieces, [piece])

    def test_piece_without_acquisition_is_allowed(self):
        piece = make_piece()
        self.assertIsNone(piece.acquisition)

    def test_deleting_piece_deletes_its_media(self):
        piece = make_piece()
        make_media(piece, "media/a.jpg")
        make_media(piece, "media/b.jpg", view="back")
        self.assertEqual(Media.query.count(), 2)

        db.session.delete(piece)
        db.session.commit()

        self.assertEqual(Media.query.count(), 0)

    def test_media_img_src_must_be_unique(self):
        first = make_piece("a")
        second = make_piece("b")
        make_media(first, "media/same.jpg")

        db.session.add(Media(img_src="media/same.jpg", media_type="piece",
                             view="front", closet_piece_id=second.id))
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()


# ======================================================================================
# FORM: AddClosetPieceForm (used by backstage + edit)
# ======================================================================================
class TestAddClosetPieceForm(BaseTestCase):
    def build_form(self, **overrides):
        with app.test_request_context(method="POST", data=self.form_data(**overrides)):
            form = AddClosetPieceForm()
            form.validate()
            return form

    @staticmethod
    def form_data(**overrides):
        data = piece_form_data()
        data.update(overrides)
        # drop keys explicitly set to None so we can simulate a missing field
        return {k: v for k, v in data.items() if v is not None}

    def test_valid_with_only_required_fields(self):
        form = self.build_form(brand=None, year_made=None, store_name=None,
                               store_location=None, year_acquired=None)
        self.assertEqual(form.errors, {})

    def test_name_is_required(self):
        form = self.build_form(name="")
        self.assertIn("name", form.errors)

    def test_category_is_required(self):
        form = self.build_form(category=None)
        self.assertIn("category", form.errors)

    def test_category_must_be_one_of_the_choices(self):
        form = self.build_form(category="hats")
        self.assertIn("category", form.errors)

    def test_credit_type_is_required(self):
        form = self.build_form(credit_type=None)
        self.assertIn("credit_type", form.errors)

    def test_credit_type_must_be_one_of_the_choices(self):
        form = self.build_form(credit_type="stolen")
        self.assertIn("credit_type", form.errors)

    def test_blank_year_acquired_is_allowed(self):
        form = self.build_form(year_acquired="")
        self.assertNotIn("year_acquired", form.errors)

    def test_year_acquired_must_be_a_number(self):
        form = self.build_form(year_acquired="last summer")
        self.assertIn("year_acquired", form.errors)

    def test_image_fields_are_optional(self):
        form = self.build_form(front_img_src="", back_img_src="", texture_img_src="")
        self.assertEqual(form.errors, {})

    @unittest.expectedFailure
    def test_alt_text_over_200_chars_is_rejected(self):
        # labels say "200 char max" and Media.alt_text is String(200), but the form
        # has no Length(max=200) validator (SQLite won't enforce it either)
        form = self.build_form(front_alt_text="x" * 201)
        self.assertIn("front_alt_text", form.errors)


# ======================================================================================
# ROUTE: auth (just what the closet pages depend on)
# ======================================================================================
class TestLogin(BaseTestCase):
    def test_correct_password_logs_in_and_redirects_home(self):
        response = self.login_as_admin()

        self.assert_redirects_to(response, "index")
        with self.client.session_transaction() as sess:
            self.assertIn("_user_id", sess)

    def test_wrong_password_does_not_log_in(self):
        self.login_as_admin()
        self.client.get("/logout")

        with captured_flashes() as flashes:
            response = self.client.post("/login", data={"username": "rero", "password": "nope"})

        self.assertEqual(response.status_code, 200)
        with self.client.session_transaction() as sess:
            self.assertNotIn("_user_id", sess)
        self.assertIn("oops, incorrect password!", [msg for _, msg in flashes])

    def test_logout_ends_session(self):
        self.login_as_admin()
        self.client.get("/logout")
        with self.client.session_transaction() as sess:
            self.assertNotIn("_user_id", sess)

    @unittest.expectedFailure
    def test_login_before_setup_does_not_crash(self):
        # /login does user.password_hash with no check that the user exists
        response = self.client.post("/login", data={"username": "rero", "password": "x"})
        self.assertEqual(response.status_code, 200)


# ======================================================================================
# ROUTE: /closet-pieces and /closet-pieces/<code>
# ======================================================================================
class TestClosetPieceListing(BaseTestCase):
    def test_logged_out_gets_public_template(self):
        make_piece()
        with captured_templates() as rendered:
            response = self.client.get("/closet-pieces")

        self.assertEqual(response.status_code, 200)
        self.assertIn("closet-pieces-public.html", template_names(rendered))

    def test_logged_in_gets_admin_template(self):
        make_piece()
        self.login_as_admin()
        with captured_templates() as rendered:
            response = self.client.get("/closet-pieces")

        self.assertEqual(response.status_code, 200)
        self.assertIn("closet-pieces-admin.html", template_names(rendered))

    def test_listing_passes_every_piece_and_the_body_class(self):
        make_piece("a", "tops")
        make_piece("b", "shoes")
        with captured_templates() as rendered:
            self.client.get("/closet-pieces")

        context = context_for(rendered, "closet-pieces-public.html")
        self.assertEqual({p.name for p in context["closet"]}, {"a", "b"})
        self.assertEqual(context["body_class"], "closet-landing")

    def test_empty_closet_still_renders(self):
        response = self.client.get("/closet-pieces")
        self.assertEqual(response.status_code, 200)


class TestViewClosetPiece(BaseTestCase):
    def test_unknown_code_is_404(self):
        self.assertEqual(self.client.get("/closet-pieces/tops_999").status_code, 404)

    def test_logged_out_gets_public_template(self):
        piece = make_piece()
        with captured_templates() as rendered:
            response = self.client.get(f"/closet-pieces/{piece.code}")

        self.assertEqual(response.status_code, 200)
        self.assertIn("view-piece-public.html", template_names(rendered))

    def test_front_and_back_media_are_picked_by_view(self):
        piece = make_piece()
        front = make_media(piece, "media/front.jpg", view="front")
        back = make_media(piece, "media/back.jpg", view="back")
        with captured_templates() as rendered:
            self.client.get(f"/closet-pieces/{piece.code}")

        context = context_for(rendered, "view-piece-public.html")
        self.assertEqual(context["front_media"], front)
        self.assertEqual(context["back_media"], back)

    def test_piece_media_with_no_view_counts_as_front(self):
        piece = make_piece()
        legacy = make_media(piece, "media/legacy.jpg", view=None)
        with captured_templates() as rendered:
            self.client.get(f"/closet-pieces/{piece.code}")

        context = context_for(rendered, "view-piece-public.html")
        self.assertEqual(context["front_media"], legacy)
        self.assertIsNone(context["back_media"])

    def test_texture_is_never_used_as_front_or_back(self):
        piece = make_piece()
        make_media(piece, "media/texture.jpg", media_type="texture", view=None)
        with captured_templates() as rendered:
            self.client.get(f"/closet-pieces/{piece.code}")

        context = context_for(rendered, "view-piece-public.html")
        self.assertIsNone(context["front_media"])
        self.assertIsNone(context["back_media"])

    def test_piece_with_no_media_renders(self):
        piece = make_piece()
        self.assertEqual(self.client.get(f"/closet-pieces/{piece.code}").status_code, 200)


class TestViewPieceAdminTemplate(BaseTestCase):
    """renders the real view-piece-admin.html"""

    def get_admin_page(self, piece):
        self.login_as_admin()
        response = self.client.get(f"/closet-pieces/{piece.code}")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_shows_name_core_info_and_edit_link(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        piece.brand = "everlane"
        db.session.commit()

        html = self.get_admin_page(piece)

        self.assertIn("linen shirt", html)
        self.assertIn("everlane", html)
        self.assertIn(f"/edit-closet-piece/{piece.code}", html)

    def test_purchase_shows_store_and_year(self):
        piece = make_piece("coat", "tops", credit_type="purchase",
                           store_name="uniqlo", store_location="soho", year_acquired=2022)
        html = self.get_admin_page(piece)

        self.assertIn("purchased at", html)
        self.assertIn("uniqlo, soho", html)
        self.assertIn("2022", html)

    def test_piece_without_acquisition_renders(self):
        piece = make_piece("no acquisition")
        self.get_admin_page(piece)

    def test_deaccessioned_piece_shows_notes(self):
        piece = make_piece("old jeans", "bottoms", credit_type="thrift")
        piece.deaccessioned = True
        piece.deaccessioned_notes = "donated back"
        db.session.commit()

        html = self.get_admin_page(piece)

        self.assertIn("deaccessioned", html)
        self.assertIn("donated back", html)

    def test_thrifted_piece_says_thrifted(self):
        # template compares piece.credit_type, which doesn't exist; it should be acq.credit_type
        piece = make_piece("vest", "tops", credit_type="thrift", store_name="goodwill")
        self.assertIn("thrifted at", self.get_admin_page(piece))

    def test_gift_says_gift(self):
        piece = make_piece("scarf", "accessories", credit_type="gift", from_who="mom")
        html = self.get_admin_page(piece)
        self.assertIn("a gift from", html)

    # ---- what details are shown ----
    def test_shows_category_credit_type_and_year_made(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        piece.year_made = "1998"
        db.session.commit()

        html = self.get_admin_page(piece)

        self.assertIn(">tops<", html)      # category pill
        self.assertIn(">thrift<", html)    # acquisition type pill
        self.assertIn("1998", html)

    @unittest.expectedFailure
    def test_missing_brand_and_year_do_not_print_none(self):
        # same as the public page: null brand / year_made render as "None"
        piece = make_piece("bare", "tops", credit_type="thrift")
        self.assertNotIn("<p>None</p>", self.get_admin_page(piece))

    # ---- images + default image handling ----
    def test_front_image_uses_static_path_and_its_alt_text(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        make_media(piece, "media/front.jpg", alt_text="blue linen shirt")

        html = self.get_admin_page(piece)

        self.assertIn('src="/static/media/front.jpg"', html)
        self.assertIn('alt="blue linen shirt"', html)

    def test_alt_text_falls_back_to_piece_name(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        make_media(piece, "media/front.jpg", alt_text=None)

        self.assertIn('alt="linen shirt"', self.get_admin_page(piece))

    def test_front_and_back_images_are_both_shown(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        make_media(piece, "media/front.jpg", view="front")
        make_media(piece, "media/back.jpg", view="back")

        html = self.get_admin_page(piece)

        self.assertIn("/static/media/front.jpg", html)
        self.assertIn("/static/media/back.jpg", html)

    def test_no_images_shows_placeholder(self):
        piece = make_piece("bare", "tops", credit_type="thrift")
        self.assertIn("no image", self.get_admin_page(piece))

    def test_placeholder_is_hidden_when_there_is_an_image(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        make_media(piece, "media/front.jpg")
        self.assertNotIn("no image", self.get_admin_page(piece))

    def test_texture_alone_does_not_count_as_an_image(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        make_media(piece, "media/tex.jpg", media_type="texture", view=None)

        html = self.get_admin_page(piece)

        self.assertIn("no image", html)
        self.assertNotIn("/static/media/tex.jpg", html)

    def test_loan_says_borrowed(self):
        piece = make_piece("blazer", "tops", credit_type="loan", from_who="omari")
        html = self.get_admin_page(piece)
        self.assertIn("borrowed from", html)
        self.assertIn("omari", html)


# ======================================================================================
# ROUTE: /backstage (create a piece)
# ======================================================================================
class TestBackstage(BaseTestCase):
    def test_logged_out_sees_login_form_not_the_add_form(self):
        with captured_templates() as rendered:
            response = self.client.get("/backstage")

        self.assertEqual(response.status_code, 200)
        self.assertIn("login.html", template_names(rendered))
        self.assertNotIn("backstage.html", template_names(rendered))

    def test_logged_out_post_cannot_create_a_piece(self):
        self.client.post("/backstage", data=piece_form_data())
        self.assertEqual(ClosetPiece.query.count(), 0)

    def test_admin_alias_route_matches_backstage(self):
        self.login_as_admin()
        with captured_templates() as rendered:
            self.client.get("/admin")
        self.assertIn("backstage.html", template_names(rendered))

    def test_logged_in_sees_add_form(self):
        self.login_as_admin()
        with captured_templates() as rendered:
            response = self.client.get("/backstage")

        self.assertEqual(response.status_code, 200)
        self.assertIn("backstage.html", template_names(rendered))
        self.assertIn("add piece", response.get_data(as_text=True))

    def test_creates_piece_and_acquisition(self):
        self.login_as_admin()
        response = self.client.post("/backstage", data=piece_form_data())

        self.assert_redirects_to(response, "backstage")

        piece = ClosetPiece.query.one()
        self.assertEqual(piece.code, "accessories_1")
        self.assertEqual(piece.name, "silk scarf")
        self.assertEqual(piece.brand, "vintage")
        self.assertEqual(piece.year_made, "1985")

        acq = piece.acquisition
        self.assertEqual(acq.credit_type, "thrift")
        self.assertEqual(acq.store_name, "buffalo exchange")
        self.assertEqual(acq.store_location, "brooklyn")
        self.assertEqual(acq.year_acquired, 2021)

    def test_gift_records_who_it_came_from(self):
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(
            credit_type="gift", from_who="mom", store_name="", store_location="", year_acquired=""))

        acq = ClosetPiece.query.one().acquisition
        self.assertEqual((acq.credit_type, acq.from_who), ("gift", "mom"))

    def test_flashes_confirmation(self):
        self.login_as_admin()
        with captured_flashes() as flashes:
            self.client.post("/backstage", data=piece_form_data())
        self.assertIn("new closet piece added: silk scarf!", [m for _, m in flashes])

    def test_creates_front_back_and_texture_media(self):
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(
            front_img_src="media/f.jpg", front_alt_text="front alt",
            back_img_src="media/b.jpg", back_alt_text="back alt",
            texture_img_src="media/t.jpg", texture_alt_text="texture alt",
        ))

        piece = ClosetPiece.query.one()
        by_key = {(m.media_type, m.view): m for m in piece.media}
        self.assertEqual(set(by_key), {("piece", "front"), ("piece", "back"), ("texture", None)})
        self.assertEqual(by_key[("piece", "front")].img_src, "media/f.jpg")
        self.assertEqual(by_key[("piece", "front")].alt_text, "front alt")
        self.assertEqual(by_key[("piece", "back")].img_src, "media/b.jpg")
        self.assertEqual(by_key[("texture", None)].img_src, "media/t.jpg")

    def test_blank_image_fields_create_no_media(self):
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(front_img_src="   "))
        self.assertEqual(Media.query.count(), 0)

    def test_blank_optional_values_are_stored_as_null(self):
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(
            year_acquired="", year_made="", front_img_src="media/f.jpg", front_alt_text=""))

        piece = ClosetPiece.query.one()
        self.assertIsNone(piece.year_made)
        self.assertIsNone(piece.acquisition.year_acquired)
        self.assertIsNone(piece.media[0].alt_text)

    def test_second_piece_in_same_category_increments_code(self):
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(name="one"))
        self.client.post("/backstage", data=piece_form_data(name="two"))
        self.assertEqual([p.code for p in ClosetPiece.query.order_by(ClosetPiece.id)],
                         ["accessories_1", "accessories_2"])

    def test_missing_name_creates_nothing_and_flashes_error(self):
        self.login_as_admin()
        with captured_flashes() as flashes:
            response = self.client.post("/backstage", data=piece_form_data(name=""))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ClosetPiece.query.count(), 0)
        self.assertEqual(Acquisition.query.count(), 0)
        self.assertTrue(any(c == "danger" and "item name" in m for c, m in flashes))

    def test_invalid_category_creates_nothing(self):
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(category="hats"))
        self.assertEqual(ClosetPiece.query.count(), 0)

    @unittest.expectedFailure
    def test_reusing_an_image_path_shows_an_error_instead_of_crashing(self):
        # Media.img_src is unique, so a second piece pointing at the same file raises
        # IntegrityError -> 500. decide: validate in the form, or drop unique=True.
        self.login_as_admin()
        self.client.post("/backstage", data=piece_form_data(name="one", front_img_src="media/x.jpg"))
        response = self.client.post("/backstage", data=piece_form_data(name="two", front_img_src="media/x.jpg"))
        self.assertEqual(response.status_code, 200)


# ======================================================================================
# ROUTE: /edit-closet-piece/<code>
# ======================================================================================
class TestEditClosetPiece(BaseTestCase):
    def setUp(self):
        super().setUp()
        self.piece = make_piece("linen shirt", "tops", credit_type="thrift",
                                store_name="goodwill", store_location="queens", year_acquired=2020)
        self.piece.brand = "everlane"
        db.session.commit()
        self.front = make_media(self.piece, "media/front.jpg", view="front", alt_text="front alt")
        self.url = f"/edit-closet-piece/{self.piece.code}"

    def edit(self, **overrides):
        base = piece_form_data(name="linen shirt", category="tops", brand="everlane",
                               year_made="", store_name="goodwill", store_location="queens",
                               year_acquired="2020", front_img_src="media/front.jpg",
                               front_alt_text="front alt", deaccessioned_notes="")
        base.update(overrides)
        return self.client.post(self.url, data=base)

    # ---- access ----
    def test_logged_out_gets_unauthorized_page(self):
        with captured_templates() as rendered:
            self.client.get(self.url)
        self.assertIn("unauthorized-public.html", template_names(rendered))

    def test_logged_out_post_changes_nothing(self):
        self.edit(name="hacked")
        self.assertEqual(ClosetPiece.query.one().name, "linen shirt")

    def test_unknown_code_is_404(self):
        self.login_as_admin()
        self.assertEqual(self.client.get("/edit-closet-piece/tops_999").status_code, 404)

    # ---- GET prefill ----
    def test_get_prefills_form_from_piece_acquisition_and_media(self):
        self.login_as_admin()
        with captured_templates() as rendered:
            response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        form = context_for(rendered, "edit-piece.html")["form"]
        self.assertEqual(form.name.data, "linen shirt")
        self.assertEqual(form.brand.data, "everlane")
        self.assertEqual(form.credit_type.data, "thrift")
        self.assertEqual(form.store_name.data, "goodwill")
        self.assertEqual(form.year_acquired.data, 2020)
        self.assertEqual(form.front_img_src.data, "media/front.jpg")
        self.assertEqual(form.front_alt_text.data, "front alt")
        self.assertFalse(form.back_img_src.data)

    # ---- POST: core fields ----
    def test_post_updates_core_fields_and_redirects_to_view_page(self):
        self.login_as_admin()
        response = self.edit(name="linen shirt (cropped)", brand="uniqlo", year_made="2019")

        self.assert_redirects_to(response, "view_closet_piece", code=self.piece.code)
        piece = ClosetPiece.query.one()
        self.assertEqual(piece.name, "linen shirt (cropped)")
        self.assertEqual(piece.brand, "uniqlo")
        self.assertEqual(piece.year_made, "2019")

    def test_post_flashes_success(self):
        self.login_as_admin()
        with captured_flashes() as flashes:
            self.edit()
        self.assertIn(("success", "linen shirt updated successfully!"), flashes)

    def test_changing_category_keeps_the_original_code(self):
        # codes are permanent ids; they do not follow the category
        self.login_as_admin()
        self.edit(category="bottoms")

        piece = ClosetPiece.query.one()
        self.assertEqual(piece.category, "bottoms")
        self.assertEqual(piece.code, "tops_1")

    def test_invalid_post_changes_nothing(self):
        self.login_as_admin()
        response = self.edit(name="")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(ClosetPiece.query.one().name, "linen shirt")

    # ---- POST: acquisition ----
    def test_post_updates_existing_acquisition_without_adding_a_row(self):
        self.login_as_admin()
        self.edit(credit_type="purchase", store_name="uniqlo", year_acquired="2023")

        self.assertEqual(Acquisition.query.count(), 1)
        acq = ClosetPiece.query.one().acquisition
        self.assertEqual((acq.credit_type, acq.store_name, acq.year_acquired),
                         ("purchase", "uniqlo", 2023))

    def test_post_creates_acquisition_when_piece_has_none(self):
        bare = make_piece("bare", "shoes")
        self.login_as_admin()
        self.client.post(f"/edit-closet-piece/{bare.code}",
                         data=piece_form_data(name="bare", category="shoes", credit_type="gift",
                                              from_who="mom"))

        acq = ClosetPiece.query.filter_by(code=bare.code).one().acquisition
        self.assertEqual((acq.credit_type, acq.from_who), ("gift", "mom"))

    def test_blank_year_acquired_is_saved_as_null(self):
        self.login_as_admin()
        self.edit(year_acquired="")
        self.assertIsNone(ClosetPiece.query.one().acquisition.year_acquired)

    # ---- POST: deaccession ----
    def test_can_deaccession_with_notes_and_then_restore(self):
        self.login_as_admin()
        self.edit(deaccessioned="y", deaccessioned_notes="donated")
        piece = ClosetPiece.query.one()
        self.assertTrue(piece.deaccessioned)
        self.assertEqual(piece.deaccessioned_notes, "donated")

        self.edit()  # checkbox unchecked, notes blank
        piece = ClosetPiece.query.one()
        self.assertFalse(piece.deaccessioned)
        self.assertIsNone(piece.deaccessioned_notes)

    # ---- POST: media ----
    def test_post_updates_existing_front_media_in_place(self):
        self.login_as_admin()
        self.edit(front_img_src="media/new-front.jpg", front_alt_text="new alt")

        self.assertEqual(Media.query.count(), 1)
        media = Media.query.one()
        self.assertEqual((media.img_src, media.alt_text), ("media/new-front.jpg", "new alt"))
        self.assertEqual(media.id, self.front.id)

    def test_blank_image_path_deletes_existing_media(self):
        self.login_as_admin()
        self.edit(front_img_src="")
        self.assertEqual(Media.query.count(), 0)

    def test_post_adds_back_and_texture_media(self):
        self.login_as_admin()
        self.edit(back_img_src="media/back.jpg", back_alt_text="back alt",
                  texture_img_src="media/tex.jpg")

        by_key = {(m.media_type, m.view): m.img_src for m in ClosetPiece.query.one().media}
        self.assertEqual(by_key, {
            ("piece", "front"): "media/front.jpg",
            ("piece", "back"): "media/back.jpg",
            ("texture", None): "media/tex.jpg",
        })

    def test_legacy_front_media_without_view_gets_view_set_on_save(self):
        make_piece_legacy = make_piece("legacy", "shoes", credit_type="thrift")
        legacy = make_media(make_piece_legacy, "media/legacy.jpg", view=None)
        self.login_as_admin()
        self.client.post(f"/edit-closet-piece/{make_piece_legacy.code}",
                         data=piece_form_data(name="legacy", category="shoes",
                                              front_img_src="media/legacy.jpg"))

        self.assertEqual(db.session.get(Media, legacy.id).view, "front")


# ======================================================================================
# ROUTE: /api/closet-pieces
# ======================================================================================
class TestClosetPiecesApi(BaseTestCase):
    def test_empty_closet_returns_empty_list(self):
        response = self.client.get("/api/closet-pieces")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), [])

    def test_returns_piece_acquisition_and_first_image(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift",
                           store_name="goodwill", store_location="queens", year_acquired=2020)
        make_media(piece, "media/front.jpg", alt_text="front alt")

        data = self.client.get("/api/closet-pieces").get_json()

        self.assertEqual(len(data), 1)
        self.assertEqual(data[0], {
            "id": piece.id, "code": "tops_1", "name": "linen shirt", "category": "tops",
            "brand": None, "year_made": None, "year_acquired": 2020,
            "deaccessioned": False, "deaccessioned_notes": None,
            "credit_type": "thrift", "store_name": "goodwill", "store_location": "queens",
            "from_who": None, "img_src": "media/front.jpg", "alt_text": "front alt",
        })

    @unittest.expectedFailure
    def test_piece_without_images_does_not_break_the_endpoint(self):
        # piece.piece_images[0] raises IndexError
        make_piece("no image", "tops", credit_type="thrift")
        self.assertEqual(self.client.get("/api/closet-pieces").status_code, 200)

    @unittest.expectedFailure
    def test_piece_without_acquisition_does_not_break_the_endpoint(self):
        # piece.acquisition.year_acquired raises AttributeError on None
        piece = make_piece("no acquisition", "tops")
        make_media(piece, "media/x.jpg")
        self.assertEqual(self.client.get("/api/closet-pieces").status_code, 200)


# ======================================================================================
# TEMPLATES: closet listing (public + admin) -- real closet-pieces-*.html
# ======================================================================================
class TestClosetListingPage(BaseTestCase):
    def get_listing(self, admin=False):
        if admin:
            self.login_as_admin()
        response = self.client.get("/closet-pieces")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    # ---- the data-* attributes main.js filters on ----
    def test_card_has_lowercased_data_attributes_for_js_filtering(self):
        piece = make_piece("Linen Shirt", "Tops", credit_type="Thrift")
        piece.brand = "Everlane"
        db.session.commit()

        html = self.get_listing()

        self.assertIn('data-name="linen shirt"', html)
        self.assertIn('data-category="tops"', html)
        self.assertIn('data-brand="everlane"', html)
        self.assertIn('data-credit-type="thrift"', html)
        self.assertIn('data-deaccessioned="false"', html)

    def test_missing_brand_and_acquisition_give_empty_data_attributes(self):
        make_piece("bare", "tops")
        html = self.get_listing()

        self.assertIn('data-brand=""', html)
        self.assertIn('data-credit-type=""', html)

    def test_every_form_category_has_a_filter_button(self):
        # the sidebar buttons and the add/edit form must agree on category names
        html = self.get_listing()
        with app.test_request_context():
            categories = [value for value, _ in AddClosetPieceForm().category.choices]

        for category in categories:
            self.assertIn(f'data-category="{category}"', html)
        self.assertIn('data-category="all"', html)

    def test_search_input_exists_with_the_id_main_js_expects(self):
        self.assertIn('id="closet-search-input"', self.get_listing())

    # ---- card text ----
    def test_card_byline_variants(self):
        both = make_piece("a", "tops"); both.brand, both.year_made = "everlane", "2019"
        brand_only = make_piece("b", "tops"); brand_only.brand = "uniqlo"
        neither = make_piece("c", "tops")
        db.session.commit()

        html = self.get_listing()

        self.assertIn("by everlane, 2019", html)
        self.assertIn("by uniqlo", html)
        self.assertIn("by unknown designer", html)

    def test_deaccessioned_card_is_labelled_and_flagged(self):
        piece = make_piece("old jeans", "bottoms")
        piece.deaccessioned = True
        db.session.commit()

        html = self.get_listing()

        self.assertIn("old jeans (deaccessioned)", html)
        self.assertIn('data-deaccessioned="true"', html)

    # ---- card image ----
    def test_card_shows_first_piece_image_with_piece_name_as_alt(self):
        piece = make_piece("linen shirt", "tops")
        make_media(piece, "media/front.jpg", alt_text="some other alt")

        html = self.get_listing()

        self.assertIn('src="/static/media/front.jpg"', html)
        self.assertIn('alt="linen shirt"', html)

    def test_card_without_media_shows_placeholder(self):
        make_piece("bare", "tops")
        self.assertIn("no image", self.get_listing())

    @unittest.expectedFailure
    def test_piece_with_only_a_texture_does_not_break_the_page(self):
        # template checks `piece.media` (truthy because of the texture) and then reads
        # piece.piece_images[0], which doesn't exist -> the whole closet page errors
        piece = make_piece("texture only", "tops")
        make_media(piece, "media/tex.jpg", media_type="texture", view=None)
        self.get_listing()

    # ---- links ----
    def test_admin_cards_link_to_view_and_edit(self):
        piece = make_piece("linen shirt", "tops")
        html = self.get_listing(admin=True)

        self.assertIn(f'href="/closet-pieces/{piece.code}"', html)
        self.assertIn(f'href="/edit-closet-piece/{piece.code}"', html)

    def test_public_cards_have_no_edit_link(self):
        piece = make_piece("linen shirt", "tops")
        self.assertNotIn(f"/edit-closet-piece/{piece.code}", self.get_listing())

    def test_public_card_view_button_links_to_the_piece(self):
        piece = make_piece("linen shirt", "tops")
        self.assertIn(f'href="/closet-pieces/{piece.code}"', self.get_listing())

    @unittest.expectedFailure
    def test_admin_add_new_piece_button_goes_to_backstage(self):
        # the button's href is url_for('index'), not the backstage add form
        html = self.get_listing(admin=True)
        self.assertRegex(html, r'id="closet-page-add-piece-button"\s+href="/(backstage|admin)"')


# ======================================================================================
# TEMPLATES: public view page -- real view-piece-public.html
# ======================================================================================
class TestViewPiecePublicPage(BaseTestCase):
    def get_public_page(self, piece):
        response = self.client.get(f"/closet-pieces/{piece.code}")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_shows_name_category_brand_and_year_made(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        piece.brand, piece.year_made = "everlane", "1998"
        db.session.commit()

        html = self.get_public_page(piece)

        self.assertIn("linen shirt", html)
        self.assertIn(">tops<", html)
        self.assertIn("everlane", html)
        self.assertIn("1998", html)

    def test_does_not_show_admin_controls(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        self.assertNotIn("update piece", self.get_public_page(piece))

    def test_front_and_back_images_and_alt_fallback(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        make_media(piece, "media/front.jpg", view="front", alt_text="blue shirt")
        make_media(piece, "media/back.jpg", view="back", alt_text=None)

        html = self.get_public_page(piece)

        self.assertIn('src="/static/media/front.jpg"', html)
        self.assertIn('alt="blue shirt"', html)
        self.assertIn('src="/static/media/back.jpg"', html)
        self.assertIn('alt="linen shirt"', html)

    def test_no_images_shows_placeholder(self):
        piece = make_piece("bare", "tops", credit_type="thrift")
        self.assertIn("no image", self.get_public_page(piece))

    @unittest.expectedFailure
    def test_missing_brand_and_year_do_not_print_none(self):
        # {{ piece.brand }} renders the string "None" when the value is null
        piece = make_piece("bare", "tops", credit_type="thrift")
        self.assertNotIn("<p>None</p>", self.get_public_page(piece))

    # ---- acquisition info ----
    def test_shows_acquisition_type(self):
        piece = make_piece("coat", "tops", credit_type="purchase", store_name="uniqlo")
        self.assertIn(">purchase<", self.get_public_page(piece))

    def test_shows_store_name_and_location_for_purchases(self):
        piece = make_piece("coat", "tops", credit_type="purchase",
                           store_name="uniqlo", store_location="soho")
        self.assertIn("uniqlo in soho", self.get_public_page(piece))

    def test_shows_store_for_thrifted_pieces(self):
        piece = make_piece("vest", "tops", credit_type="thrift", store_name="goodwill")
        self.assertIn("goodwill", self.get_public_page(piece))

    def test_shows_year_acquired(self):
        piece = make_piece("coat", "tops", credit_type="purchase", year_acquired=2022)
        self.assertIn("acquired in 2022", self.get_public_page(piece))

    def test_piece_without_acquisition_shows_no_acquisition_details(self):
        piece = make_piece("bare", "tops")
        html = self.get_public_page(piece)

        self.assertNotIn("acquired in", html)
        self.assertNotIn('<p class="tag"></p>', html)

    def test_missing_year_acquired_hides_the_line(self):
        piece = make_piece("coat", "tops", credit_type="purchase", store_name="uniqlo")
        self.assertNotIn("acquired in", self.get_public_page(piece))

    def test_gift_shows_who_it_came_from(self):
        piece = make_piece("scarf", "accessories", credit_type="gift", from_who="mom")
        html = self.get_public_page(piece)

        self.assertIn(">gift<", html)
        self.assertIn("a gift from mom", html)

    def test_loan_shows_who_it_was_borrowed_from(self):
        piece = make_piece("blazer", "tops", credit_type="loan", from_who="omari")
        self.assertIn("borrowed from omari", self.get_public_page(piece))

    def test_purchase_does_not_show_a_gift_or_loan_line(self):
        piece = make_piece("coat", "tops", credit_type="purchase", store_name="uniqlo")
        html = self.get_public_page(piece)

        self.assertNotIn("a gift from", html)
        self.assertNotIn("borrowed from", html)

    # ---- deaccession ----
    def test_deaccessioned_piece_shows_label_and_notes(self):
        piece = make_piece("old jeans", "bottoms", credit_type="thrift")
        piece.deaccessioned = True
        piece.deaccessioned_notes = "donated back"
        db.session.commit()

        html = self.get_public_page(piece)

        self.assertIn("<strong>deaccessioned</strong>", html)
        self.assertIn("donated back", html)

    def test_deaccessioned_without_notes_shows_label_only(self):
        piece = make_piece("old jeans", "bottoms", credit_type="thrift")
        piece.deaccessioned = True
        db.session.commit()

        self.assertIn("<strong>deaccessioned</strong>", self.get_public_page(piece))

    def test_deaccessioned_piece_with_no_acquisition_still_shows_label(self):
        piece = make_piece("old jeans", "bottoms")
        piece.deaccessioned = True
        db.session.commit()

        self.assertIn("<strong>deaccessioned</strong>", self.get_public_page(piece))

    def test_active_piece_does_not_show_deaccession_label(self):
        piece = make_piece("linen shirt", "tops", credit_type="thrift")
        piece.deaccessioned_notes = "leftover note"  # notes alone must not show
        db.session.commit()

        html = self.get_public_page(piece)

        self.assertNotIn("deaccessioned", html)
        self.assertNotIn("leftover note", html)


# ======================================================================================
# TEMPLATES: landing page
# ======================================================================================
class TestLandingPage(BaseTestCase):
    def test_logged_out_home_renders_with_login_link(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('href="/login"', response.get_data(as_text=True))

    def test_home_alias_route_works(self):
        self.assertEqual(self.client.get("/home").status_code, 200)


if __name__ == "__main__":
    unittest.main()
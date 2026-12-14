from flask import Flask, render_template, request, flash, redirect, url_for, session, jsonify
from extensions import db, csrf, login_manager
from forms import *
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin, current_user, login_user, logout_user
from flask_migrate import Migrate
import json
import os
import calendar

app = Flask(__name__, instance_relative_config=True)
app.config['SECRET_KEY'] = 'archiveround2'
app.config["SQLALCHEMY_DATABASE_URI"] = (
    "sqlite:///" + os.path.join(app.instance_path, "outfitarchive.db")
)
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

print("DATABASE:", os.path.join(app.instance_path, "outfitarchive.db"))

# initialize extensions
db.init_app(app)
csrf.init_app(app)
login_manager.init_app(app)
login_manager.login_view = 'login'
migrate = Migrate(app, db)

# importing models after db is initialized
from models import User, Media, ClosetPiece, Acquisition, OutfitPieces, Outfit, CategoryCounter

# loading users 
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

#____________________________________________________________________________________________________
# HOME PAGE
#____________________________________________________________________________________________________
@app.route('/', methods=["GET", "POST"])
@app.route('/home', methods=["GET", "POST"])
def index():
    if current_user.is_authenticated: 
        return render_template("landing-admin.html", current_user=current_user)

    else:
        return render_template("landing-public.html")

#____________________________________________________________________________________________________
# SETUP PAGE + USER MANAGEMENT | password: fashiontech
#____________________________________________________________________________________________________
@app.route('/setup', methods=["GET", "POST"])
def setup():
    if User.query.filter_by(username='rero').first():
        flash("admin account already exists! log in for archival access")
        return redirect(url_for('login'))

    form = SetPasswordForm()
    if form.validate_on_submit():
        user = User(username='rero')
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash('admin account created!')
        return redirect(url_for('login'))
    
    elif request.method == "POST":
        # if form submitted but validation fails
        for field, errors in form.errors.items():
            for error in errors:
                flash(f"Error in {getattr(form, field).label.text}: {error}", "danger")

    return render_template('setup.html', form=form)

@app.route('/login', methods=["GET", "POST"])
def login():
    form = LogInForm()

    if form.validate_on_submit():
        user = User.query.filter_by(username='rero').first()
        password = form.password.data

        #validate password data
        if not check_password_hash(user.password_hash, password):
            flash("oops, incorrect password!")
            return render_template("login.html", form=form)

        #log user in
        login_user(user, remember=form.remember_me.data)
        flash("accessed! redirecting to home page")
        return redirect(url_for("index"))

    return render_template("login.html", form=form)

@app.route('/logout', methods=["GET", "POST"])
def logout():
    if current_user.is_authenticated:
        logout_user() 
        flash("bye! xoxo", "info")
    return redirect(url_for("index"))

#____________________________________________________________________________________________________
# ADMIN DASHBOARD | BACKSTAGE
#____________________________________________________________________________________________________
@app.route('/backstage', methods=["GET", "POST"])
@app.route('/admin', methods=["GET", "POST"])
def backstage():
    if current_user.is_authenticated:
        form = AddClosetPieceForm()

        # --- Create a new closet piece on submit ---
        if form.validate_on_submit():

            # Create acquisition
            acquisition = Acquisition(
                year_acquired=form.year_acquired.data or None,
                credit_type=form.credit_type.data,
                store_name=form.store_name.data,
                store_location=form.store_location.data,
                from_who=form.from_who.data
            )

            db.session.add(acquisition)
            db.session.flush()

            # Create closet piece
            new_piece = ClosetPiece(
                name=form.name.data,
                category=form.category.data,
                brand=form.brand.data,
                year_made=form.year_made.data or None,
                acquisition_id=acquisition.id
            )

            db.session.add(new_piece)
            db.session.flush()

            # --- Helper to create media ---
            def add_media(media_type, img_src, alt_text, view=None):

                img_src = (img_src or "").strip()

                # Skip empty image fields
                if not img_src:
                    return

                media = Media(
                    img_src=img_src,
                    alt_text=alt_text or None,
                    media_type=media_type,
                    view=view,
                    closet_piece_id=new_piece.id
                )

                db.session.add(media)

            # Front image
            add_media(
                media_type="piece",
                img_src=form.front_img_src.data,
                alt_text=form.front_alt_text.data,
                view="front"
            )

            # Back image
            add_media(
                media_type="piece",
                img_src=form.back_img_src.data,
                alt_text=form.back_alt_text.data,
                view="back"
            )

            # Texture image
            add_media(
                media_type="texture",
                img_src=form.texture_img_src.data,
                alt_text=form.texture_alt_text.data
            )

            # Commit all changes
            db.session.commit()

            flash(f"new closet piece added: {new_piece.name}!")

            return redirect(url_for("backstage"))

        # --- Validation errors ---
        elif request.method == "POST":
            for field, errors in form.errors.items():
                for error in errors:
                    flash(
                        f"Error in {getattr(form, field).label.text}: {error}",
                        "danger"
                    )

        return render_template(
            "backstage.html",
            current_user=current_user,
            form=form
        )

    else:
        form = LogInForm()

        if form.validate_on_submit():
            user = User.query.filter_by(username="rero").first()
            password = form.password.data

            # Validate password
            if not user or not check_password_hash(
                user.password_hash, password
            ):
                flash("oops, incorrect password!")
                return render_template("login.html", form=form)

            # Log user in
            login_user(user, remember=form.remember_me.data)
            flash("accessed! redirecting to home page")
            return redirect(url_for("index"))

        return render_template("login.html", form=form)

#____________________________________________________________________________________________________
# CLOSET PIECES PAGE
#____________________________________________________________________________________________________

# view route for closet pieces _______________________________________________________________________
@app.route('/closet-pieces', methods=["GET"])
def closet_pieces():
    pieces = ClosetPiece.query.all()

    if current_user.is_authenticated:
        return render_template("closet-pieces-admin.html", closet=pieces,  body_class="closet-landing")
    else:
        return render_template("closet-pieces-public.html", closet=pieces,  body_class="closet-landing")

@app.route('/view-closet-piece/<string:code>', methods=["GET", "POST"])
def view_closet_piece_public(code):
    piece = ClosetPiece.query.filter_by(code=code).first_or_404()

    # Retrieve existing media records by their attributes
    def get_media(media_type, view=None):
        return next(
        (
            m for m in piece.media
            if m.media_type == media_type
            and (
                m.view == view
                or (view == "front" and m.view is None)
            )
        ),
        None
        )

    front_media = get_media("piece", "front")
    back_media = get_media("piece", "back")
    texture = get_media("texture")

    return render_template(
        "view-piece-public.html",
        piece=piece,
        front_media=front_media,
        back_media=back_media
    )


@app.route('/view-closet-piece/<string:code>', methods=["GET", "POST"])
def view_closet_piece_backstage(code):
    if not current_user.is_authenticated:
        return render_template("unauthorized-public.html")

    piece = ClosetPiece.query.filter_by(code=code).first_or_404()

    # Retrieve existing media records by their attributes
    def get_media(media_type, view=None):
        return next(
        (
            m for m in piece.media
            if m.media_type == media_type
            and (
                m.view == view
                or (view == "front" and m.view is None)
            )
        ),
        None
        )

    front_media = get_media("piece", "front")
    back_media = get_media("piece", "back")
    texture = get_media("texture")

    return render_template(
        "view-piece-admin.html",
        piece=piece,
        front_media=front_media,
        back_media=back_media
    )

@app.route('/edit-closet-piece/<string:code>', methods=["GET", "POST"])
def edit_closet_piece(code):
    if not current_user.is_authenticated:
        return render_template("unauthorized-public.html")

    piece = ClosetPiece.query.filter_by(code=code).first_or_404()
    form = AddClosetPieceForm(obj=piece)

    # Retrieve existing media records by their attributes
    def get_media(media_type, view=None):
        return next(
        (
            m for m in piece.media
            if m.media_type == media_type
            and (
                m.view == view
                or (view == "front" and m.view is None)
            )
        ),
        None
        )

    front_media = get_media("piece", "front")
    back_media = get_media("piece", "back")
    texture = get_media("texture")

    # --- Prefill form on GET ---
    if request.method == "GET":

        # Acquisition
        if piece.acquisition:
            form.year_acquired.data = piece.acquisition.year_acquired
            form.credit_type.data = piece.acquisition.credit_type
            form.store_name.data = piece.acquisition.store_name
            form.store_location.data = piece.acquisition.store_location
            form.from_who.data = piece.acquisition.from_who

        # Front image
        if front_media:
            form.front_img_src.data = front_media.img_src
            form.front_alt_text.data = front_media.alt_text

        # Back image
        if back_media:
            form.back_img_src.data = back_media.img_src
            form.back_alt_text.data = back_media.alt_text

        # Texture image
        if texture:
            form.texture_img_src.data = texture.img_src
            form.texture_alt_text.data = texture.alt_text

    if form.validate_on_submit():

        # --- Update piece fields ---
        piece.name = form.name.data
        piece.category = form.category.data
        piece.brand = form.brand.data
        piece.year_made = form.year_made.data or None
        piece.deaccessioned = form.deaccessioned.data
        piece.deaccessioned_notes = form.deaccessioned_notes.data or None

        # --- Update or create acquisition ---
        if piece.acquisition:
            acquisition = piece.acquisition
        else:
            acquisition = Acquisition()
            piece.acquisition = acquisition
            db.session.add(acquisition)

        acquisition.year_acquired = form.year_acquired.data or None
        acquisition.credit_type = form.credit_type.data
        acquisition.store_name = form.store_name.data
        acquisition.store_location = form.store_location.data
        acquisition.from_who = form.from_who.data

        # --- Helper to update/create/delete media ---
        def save_media(existing, media_type, img_src, alt_text, view=None):

            img_src = (img_src or "").strip()

            # If image path is empty, delete existing media
            if not img_src:
                if existing:
                    db.session.delete(existing)
                return

            # Create new media if one doesn't exist
            if not existing:
                existing = Media(
                    media_type=media_type,
                    view=view,
                    closet_piece=piece
                )
                db.session.add(existing)

            # Update media fields
            existing.view = view
            existing.img_src = img_src
            existing.alt_text = alt_text or None

        # --- Front image ---
        save_media(
            front_media,
            "piece",
            form.front_img_src.data,
            form.front_alt_text.data,
            view="front"
        )

        # --- Back image ---
        save_media(
            back_media,
            "piece",
            form.back_img_src.data,
            form.back_alt_text.data,
            view="back"
        )

        # --- Texture image ---
        save_media(
            texture,
            "texture",
            form.texture_img_src.data,
            form.texture_alt_text.data
        )

        db.session.commit()

        flash(f"{piece.name} updated successfully!", "success")
        return redirect(url_for("closet_pieces"))

    return render_template(
        "edit-piece.html",
        form=form,
        piece=piece,
        front_media=front_media,
        back_media=back_media,
        texture=texture
    )

#____________________________________________________________________________________________________
# LOOKBOOKS 
#____________________________________________________________________________________________________
@app.route('/lookbook', methods=["GET", "POST"])
def lookbook():
    if current_user.is_authenticated: 
        return render_template("lookbook-admin.html")

    else:
        return render_template("lookbook.html")

@app.route('/lookbook/<int:year>', methods=["GET"])
def display_year(year):
#     # retrieve months for selected year, with each month doing the selected photo and the hover effect
    month_names = calendar.month_name

    displayed_months = MonthlyLookbook.query.filter_by(year=year).order_by(MonthlyLookbook.month).all()
    
    if not displayed_months:
        abort(404)

    return render_template("lookbook-year.html", year=year, displayed_months=displayed_months, month_names=month_names)

# @app.route('/lookbook/<int:year>/<int:month', methods=["GET"])
# def display_month(month):
#     #retrieve daily outfits for each month
#     pass 

# API route for ClosetPieces for outfit builder ________________________________________________________
@app.route('/api/closet-pieces', methods=["GET"])
def api_closet_pieces():
    pieces = ClosetPiece.query.all()
    return jsonify([
        {
            "id": piece.id,
            "code": piece.code,
            "name": piece.name,
            "category": piece.category,
            "brand": piece.brand,
            "year_made": piece.year_made,
            "year_acquired": piece.acquisition.year_acquired,
            "deaccessioned": piece.deaccessioned,
            "deaccessioned_notes": piece.deaccessioned_notes,
            "credit_type": piece.acquisition.credit_type,
            "store_name": piece.acquisition.store_name,
            "store_location": piece.acquisition.store_location,
            "from_who": piece.acquisition.from_who,
            "img_src": piece.piece_images[0].img_src,
            "alt_text": piece.piece_images[0].alt_text
        }
        for piece in pieces
    ])

# REGULAR BASE OUTFIT TEST ROUTE ________________________________________________________
@app.route('/test-outfit', methods=["GET"])
def test_outfit():
    outfit = Outfit.query.filter_by(code="outfit_20260407_1").first_or_404()

    
    
    return render_template("regular-outfit.html", outfit=outfit)

# TEST OUTFIT BUILDER ROUTE _________________________________________________________________
@app.route('/test-log-outfit', methods=["GET", "POST"])
def log_outfit():

    if not current_user.is_authenticated:
        return redirect(url_for("login"))

    outfit_form = LogOutfitForm()

    # getting items JS outfit_payload data
    payload = json.loads(request.form.get("outfit_payload"))

    # -------------------
    # POST: create outfit
    # -------------------
    if outfit_form.validate_on_submit():

        date_worn = outfit_form.date_worn.data
        notes = outfit_form.notes.data
        tags = outfit_form.tags.data
        is_special = outfit_form.special_toggle.data


        pieces = ClosetPiece.query.filter(ClosetPiece.id.in_(payload["pieces"])).all()
        featured_texture_piece_id = payload["featured_texture_piece_id"]

        if featured_piece_id:
            featured_piece_id = int(featured_piece_id)

            if featured_piece_id not in piece_ids:
                featured_piece_id = None
        else:
            featured_piece_id = None

        new_outfit = Outfit(
            is_special=is_special,
            date_worn=date_worn,
            tags=tags,
            notes=notes,
            pieces=pieces,
            featured_texture_piece_id=featured_piece_id
        )

        db.session.add(new_outfit)
        db.session.commit()

        # add media pieces here
        media = payload["media"]

        for group, views in media.items():
            group_id = group
            
            for view, data in views.items():
                img_src = data["img_src"]
                alt_text = data["alt_text"]

                newMedia = Media(
                    img_src=img_src,
                    alt_text=alt_text,
                    media_type="outfit",
                    group_id=group_id
                )

                db.session.add(newMedia)
                outfit.media.append(newMedia)
        
        db.session.commit()


        # optional: prevent duplicate form resubmission
        return redirect(url_for("log_outfit"))

    # -------------------
    # GET: render page
    # -------------------
    return render_template(
        "outfit-log-test.html",
        outfit_form=outfit_form,
        outfit_media=outfit_media,
        outfit_alt_groups=outfit_alt_groups,
        closet_items=ClosetPiece.query.all()
    )

# OUTFIT LOG TEST ___________________________________________________________________________________
@app.route('/outfits', methods=["GET", "POST"])
def show_all_outfits():
    outfits = Outfit.query.all()

    return render_template("show_outfits_test.html", outfits=outfits)


if __name__ == "__main__":
    with app.app_context():
        #db.create_all()  # db already initialized, commented out but for future reference
        app.run(debug=True)


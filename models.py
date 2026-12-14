from extensions import db
from sqlalchemy import event
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin

# ____ user model ___________________________________________________________________________________

class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), index=True, unique=True)
    password_hash = db.Column(db.String(128))

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)
    
    def __repr__(self):
        return f"username: {self.username}"
    
# ___ association tables __________________________________________________________________________________


class OutfitPieces(db.Model):
    __tablename__ = "outfit_pieces"

    id = db.Column(db.Integer, primary_key=True)
    outfit_id = db.Column(db.Integer, db.ForeignKey("outfits.id"))
    piece_id = db.Column(db.Integer, db.ForeignKey("closet_pieces.id"))


# ____ media model _______________________________________________________________________________________

class Media(db.Model):
    __tablename__ = "media"

    id = db.Column(db.Integer, primary_key=True)

    #core info

    img_src = db.Column(db.String(400), index=True, unique=True, nullable=True)
    alt_text = db.Column(db.String(200), index=False, unique=False)
   
    #media types: piece, texture, outfit, outfit_alt, month_cover, month_gif
    media_type = db.Column(db.String(30), index=True, unique=False, nullable=True)
    
    #view options: 
    #outfit image views: front, left, back, right | pice image view: front, back
    view = db.Column(db.String(10), index=True, unique=False, nullable=True)

    #foreign keys
    outfit_id = db.Column(db.Integer, db.ForeignKey("outfits.id"), nullable=True)
    closet_piece_id = db.Column(db.Integer, db.ForeignKey("closet_pieces.id"), nullable=True)

    #group_id for outfit types ([0] = base outfit version, [1] = alt outfit 1, etc)
    group_id = db.Column(db.Integer, index=True, nullable=True, default=0)

    #relationships
    #many to many
    outfit = db.relationship("Outfit", foreign_keys=[outfit_id], back_populates="media")
    closet_piece = db.relationship("ClosetPiece", back_populates="media")

# ___ closet piece category counter ______________________________________________________________________________

class CategoryCounter(db.Model):
    __tablename__ = "category_counters"

    id = db.Column(db.Integer, primary_key=True)
    category = db.Column(db.String, unique=True, nullable=False)
    last_number = db.Column(db.Integer, default=0, nullable=False)

# ___ closet piece model ___________________________________________________________________________________

class ClosetPiece(db.Model):
    __tablename__ = "closet_pieces"
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(80), index=True, unique=True, nullable=False)

    # core info
    name = db.Column(db.String(100), index=True, unique=False)
    category = db.Column(db.String(50), index=True, unique=False)
    brand = db.Column(db.String(80), index=True, unique=False, nullable=True)
    year_made = db.Column(db.String(10), index=True, unique=False, nullable=True)
    deaccessioned = db.Column(db.Boolean, default=False, index=True, unique=False, nullable=True)
    deaccessioned_notes = db.Column(db.String(100), unique=False, nullable=True)

    # credit/acquisition info
    acquisition_id = db.Column(db.Integer, db.ForeignKey("acquisition.id"))
    acquisition = db.relationship("Acquisition", backref="closet_pieces", uselist=False)

    # ____ relationships _____

    #many to many
    outfits = db.relationship("Outfit", secondary="outfit_pieces", back_populates="pieces")

    #one to many
    media = db.relationship("Media", back_populates="closet_piece", cascade="all, delete-orphan")

    # ___ functions ____

    def __init__(self, name, category, brand=None, year_made=None, acquisition_id=None):
        self.name = name
        self.category = category
        self.brand = brand
        self.year_made = year_made
        self.acquisition_id = acquisition_id

    # ____ helper properties for images _____
    @property
    def piece_images(self):
        """all standard piece images"""
        return [m for m in self.media if m.media_type == "piece"]

    @property
    def textures(self):
        """all texture images"""
        return [m for m in self.media if m.media_type == "texture"]

@event.listens_for(ClosetPiece, "before_insert")
def generate_piece_code(mapper, connection, target):

    category = target.category

    result = connection.execute(
        CategoryCounter.__table__.select()
        .where(CategoryCounter.category == category)
    ).first()

    if result is None:
        connection.execute(
            CategoryCounter.__table__.insert().values(
                category=category,
                last_number=1
            )
        )
        counter_value = 1
    else:
        counter_value = result.last_number + 1

        connection.execute(
            CategoryCounter.__table__.update()
            .where(CategoryCounter.category == category)
            .values(last_number=counter_value)
        )

    target.code = f"{category}_{counter_value}"

# ____ outfit models ___________________________________________________________________________________

class Outfit(db.Model):
    __tablename__ = "outfits"

    #core info
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(100), index=True, unique=True)
    is_special = db.Column(db.Boolean, default=False, nullable=False)
    is_starred = db.Column(db.Boolean, default=False, nullable=False)
    date_worn = db.Column(db.Date, index=True, unique=False)
    notes = db.Column(db.String(240), nullable=True)
    tags = db.Column(db.String(50), index=True, unique=False, nullable=True)
    featured_texture_piece_id = db.Column(db.Integer, db.ForeignKey("closet_pieces.id"), name="fk_outfits_featured_texture_piece_id")

    #___relationships___

    #many to many
    pieces = db.relationship("ClosetPiece", secondary="outfit_pieces", back_populates="outfits")

    #one to many
    media = db.relationship("Media", foreign_keys=[Media.outfit_id], back_populates="outfit")
    featured_texture_piece = db.relationship("ClosetPiece", foreign_keys=[featured_texture_piece_id])

    # ___ functions  _____
    def __init__(self, date_worn, pieces, notes=None, tags=None, featured_texture_piece_id=None, is_special=None):
        self.date_worn = date_worn
        self.notes = notes
        self.tags = tags
        self.featured_texture_piece_id = featured_texture_piece_id
        self.is_special = is_special
        self.pieces = pieces

        self.generate_outfit_code()

    def generate_outfit_code(self):
        count = Outfit.query.filter_by(date_worn=self.date_worn).count()
        self.code = f"outfit_{self.date_worn.strftime('%Y%m%d')}_{count + 1}"
    

    # ___ helper properties _____

    @property
    def images(self):
        """all standard outfit images"""
        return [m for m in self.media if m.media_type == "outfit"]

    @property
    def alt_images(self):
        """all alt outfit images"""
        return [m for m in self.media if m.media_type == "outfit_alt"]

    @property
    def featured_texture(self):
        """return texture image for featured texture piece"""
        if self.featured_texture_piece:
            return self.featured_texture_piece.get_texture
        return None

    # @property
    # def month_gifs(self):
    #where do month gifs get placed? in media? 

    @property
    def get_view(self, media_type, view=None):
        """return image path for a given media_type and optional view"""
        if view:
            return next(
                (m.img_src for m in self.media if m.media_type == media_type and m.view == view), None
            )
        
        #fallback to first image of m.media_type 
        type_images = [m.img_src for m in self.media if m.media_type == media_type]
        return type_images[0] if type_images else None


# ____ monthly lookbook model _______________________________________________________________________________________
class MonthlyLookbook(db.Model):
    __tablename__ = "monthly_lookbook"

    #one entry per month, per year and months are between 1 - 12
    __table_args__ = (db.UniqueConstraint("year", "month", name="unique_lookbook_month_year"), db.CheckConstraint("month >= 1 AND month <= 12", name="valid_lookbook_month"),)

    id = db.Column(db.Integer, primary_key=True)
    year = db.Column(db.Integer, nullable=False, index=True)
    month = db.Column(db.Integer, nullable=False)

    cover_media_id = db.Column(db.Integer, db.ForeignKey("media.id"), nullable=False)
    gif_media_id = db.Column(db.Integer, db.ForeignKey("media.id"), nullable=True)

    # Relationships
    cover_media = db.relationship("Media", foreign_keys=[cover_media_id])
    gif_media = db.relationship("Media", foreign_keys=[gif_media_id])



# ___ credit/acquisition model ___________________________________________________________________________________

class Acquisition(db.Model):
    __tablename__ = "acquisition"

    id = db.Column(db.Integer, primary_key = True)
    year_acquired = db.Column(db.Integer, index=True, unique=False)
    credit_type = db.Column(db.String(50), index=True, unique=False)
    store_name = db.Column(db.String(80), index=True, unique=False, nullable=True)
    store_location = db.Column(db.String(180), index=True, unique=False, nullable=True)

    #if loan, gift
    from_who = db.Column(db.String(80), index=True, unique=False, nullable=True)



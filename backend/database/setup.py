from database import models
from database.database import Base, engine


def prepare_database():
    """Create missing tables, and add the booking rule to a database made before it existed."""
    Base.metadata.create_all(bind=engine)
    models.one_booking_per_slot.create(bind=engine, checkfirst=True)

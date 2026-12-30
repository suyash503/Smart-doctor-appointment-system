import pytest

import allergies
import services
from database import models


@pytest.mark.parametrize(
    "medicine, allergy, clashes",
    [
        ("Amoxicillin", "Penicillin", True),
        ("Augmentin 625 Duo", "penicillin allergy", True),
        ("Combiflam", "Aspirin", True),
        ("Co-trimoxazole", "Sulfa drugs", True),
        ("Cetirizine", "Cetirizine", True),
        ("Metformin", "Penicillin", False),
        ("Paracetamol tablet", "Dust allergy tablet reaction", False),
        ("Amoxicillin", "Peanuts", False),
    ],
)
def test_the_family_list(medicine, allergy, clashes):
    assert bool(allergies.warning(medicine, [allergy])) is clashes


def test_a_clash_is_refused_until_it_has_been_seen(db):
    services.add_medical_record(db, 2, "allergy", "Penicillin")
    with pytest.raises(services.BookingError, match="penicillin family. Nothing was saved"):
        services.add_prescription(db, 2, "Amoxicillin", "500mg", "twice a day")
    assert services.list_prescriptions(db, 2) == []
    assert services.add_prescription(db, 2, "Amoxicillin", "500mg", "twice a day", allergy_seen=True).id


def photo(db, medicines, records=()):
    item = services.create_photo(db, 2, "rx.png", "image/png", "none")
    return services.save_extraction(
        db, item, extracted={"medications": [{"medication": name} for name in medicines], "records": list(records)}
    )


def test_a_refused_photo_saves_nothing_at_all(db):
    services.add_medical_record(db, 2, "allergy", "Penicillin")
    item = photo(db, ["Metformin", "Augmentin"], [{"category": "condition", "title": "Diabetes"}])
    draft = services.photo_draft(item, db)
    assert [bool(row["allergy_warning"]) for row in draft["medications"]] == [False, True]

    with pytest.raises(services.BookingError, match="Augmentin"):
        services.confirm_photo(db, item.id)
    assert services.list_prescriptions(db, 2) == []
    assert db.query(models.MedicalRecord).count() == 1

    seen = [{"medication": "Augmentin", "allergy_seen": True}]
    assert len(services.confirm_photo(db, item.id, seen, [])["medications"]) == 1


def test_an_allergy_in_the_same_photo_counts(db):
    item = photo(db, ["Augmentin"], [{"category": "allergy", "title": "Penicillin"}])
    with pytest.raises(services.BookingError, match="Augmentin"):
        services.confirm_photo(db, item.id)

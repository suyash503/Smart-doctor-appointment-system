import threading
from datetime import datetime, timezone

import pytest
from sqlalchemy import inspect, text

import clinic
import seed
import services
from database import models
from database.database import engine, session_scope
from database.setup import prepare_database

MONDAY_10 = datetime(2027, 1, 4, 10)


def test_clinic_time_is_india_time():
    # 20:37 on the 29th in UTC is 02:07 on the 30th in India.
    assert clinic.to_clinic_time(datetime(2026, 12, 29, 20, 37, tzinfo=timezone.utc)) == datetime(2026, 12, 30, 2, 7)


def test_the_calendar_gives_every_day_its_date():
    assert "It is now Friday 2027-01-01, 09:10." in clinic.calendar()
    assert "Monday 2027-01-04" in clinic.calendar()


def test_a_day_has_sixteen_slots_and_sunday_has_none():
    slots = clinic.day_slots(MONDAY_10.date())
    assert (len(slots), slots[0].hour, slots[-1]) == (16, 9, datetime(2027, 1, 4, 16, 30))
    assert clinic.day_slots(datetime(2027, 1, 3).date()) == []


@pytest.mark.parametrize(
    "when, reason",
    [
        ("2020-01-01T10:00:00", "in the past"),
        ("2027-01-03T10:00:00", "not a visit time"),
        ("2027-01-04T03:00:00", "not a visit time"),
        ("2027-01-04T10:05:00", "not a visit time"),
        ("2027-01-04T17:00:00", "not a visit time"),
        ("2027-06-01T10:00:00", "days ahead"),
        ("next monday", "Invalid time format"),
        (None, "needs a date"),
    ],
)
def test_bad_times_are_refused(db, when, reason):
    with pytest.raises(services.BookingError, match=reason):
        services.create_appointment(db, 2, 1, when, "cough")


def test_a_taken_slot_is_refused_with_free_times(db):
    services.create_appointment(db, 2, 1, MONDAY_10, "cough")
    with pytest.raises(services.BookingError, match="already has an appointment.*09:30 AM.*10:30 AM"):
        services.create_appointment(db, 3, 1, MONDAY_10, "fever")


def test_booking_the_same_visit_twice_says_so(db):
    services.create_appointment(db, 2, 1, MONDAY_10, "cough")
    with pytest.raises(services.BookingError, match="This patient already has"):
        services.create_appointment(db, 2, 1, MONDAY_10, "cough")


def test_a_cancelled_slot_can_be_booked_again(db):
    first = services.create_appointment(db, 2, 1, MONDAY_10, "cough")
    services.cancel_appointment(db, first.id)
    assert services.create_appointment(db, 3, 1, MONDAY_10, "fever").status == "booked"
    with pytest.raises(services.BookingError, match="already cancelled"):
        services.cancel_appointment(db, first.id)


def test_a_doctor_cannot_be_booked_as_a_patient(db):
    with pytest.raises(services.BookingError, match="No patient"):
        services.create_appointment(db, 1, 1, MONDAY_10, "cough")


def test_eight_people_after_one_slot(db, monkeypatch):
    """Everyone sees the slot as free before anyone saves. Only the database can stop them."""
    everyone_has_looked = threading.Barrier(8)
    look = services.free_slots
    looked = set()
    results = []

    def look_then_wait(*args):
        slots = look(*args)
        if threading.get_ident() not in looked:
            looked.add(threading.get_ident())
            everyone_has_looked.wait(timeout=10)
        return slots

    def book():
        with session_scope() as own:
            try:
                results.append(services.create_appointment(own, 2, 1, MONDAY_10, "race"))
            except Exception as error:
                results.append(error)

    monkeypatch.setattr(services, "free_slots", look_then_wait)
    threads = [threading.Thread(target=book) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    refused = [item for item in results if isinstance(item, services.BookingError)]
    assert len(refused) == 7 and all("already has an appointment" in str(item) for item in refused)
    assert db.query(models.Appointment).count() == 1


def test_an_older_database_gets_the_booking_rule(db):
    with engine.begin() as connection:
        connection.execute(text("DROP INDEX one_booking_per_slot"))
    prepare_database()
    assert "one_booking_per_slot" in [index["name"] for index in inspect(engine).get_indexes("appointments")]


def test_the_demo_data_can_be_built(db):
    seed.seed_data()
    booked = db.query(models.Appointment).filter_by(status="booked").one()
    assert booked.appointment_time in clinic.day_slots(booked.appointment_time.date())

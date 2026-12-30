import json
from datetime import datetime, timedelta

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import allergies
import clinic
from database import models

RECORD_CATEGORIES = ("condition", "allergy", "surgery", "note")


class BookingError(Exception):
    pass


def parse_datetime(value, field="time"):
    if value is None:
        return None

    if isinstance(value, datetime):
        return clinic.to_clinic_time(value)

    # Models add a Z to clinic times out of habit, so it is dropped. A real offset is converted.
    try:
        return clinic.to_clinic_time(datetime.fromisoformat(str(value).replace("Z", "")))
    except ValueError:
        raise BookingError(
            f"Invalid {field} format. Use ISO format such as 2026-05-10T10:00:00."
        )


def parse_appointment_time(value):
    return parse_datetime(value, "time")


def require_patient(db: Session, patient_id: int):
    patient = (
        db.query(models.User)
        .filter(models.User.id == patient_id, models.User.role == "patient")
        .first()
    )
    if patient is None:
        raise BookingError(f"No patient found with id {patient_id}.")

    return patient


def require_doctor(db: Session, doctor_id: int):
    doctor = db.query(models.Doctor).filter(models.Doctor.id == doctor_id).first()
    if doctor is None:
        raise BookingError(f"No doctor found with id {doctor_id}.")

    return doctor


def commit(db: Session, instance=None):
    try:
        db.commit()
        if instance is not None:
            db.refresh(instance)
    except Exception:
        db.rollback()
        raise

    return instance


def list_doctors(db: Session):
    doctors = db.query(models.Doctor).all()
    return [
        {
            "id": doctor.id,
            "name": doctor.user.name if doctor.user else "Unknown",
            "specialty": doctor.specialization,
        }
        for doctor in doctors
    ]


def list_patient_appointments(db: Session, patient_id: int):
    return (
        db.query(models.Appointment)
        .filter(models.Appointment.patient_id == patient_id)
        .order_by(models.Appointment.appointment_time.asc())
        .all()
    )


def spoken(when):
    return f"{when:%A %d %B, %I:%M %p}"


def free_slots(db: Session, doctor_id: int, day):
    """Start times on one date that are still ahead of us and not booked."""
    require_doctor(db, doctor_id)

    if day > clinic.now().date() + timedelta(days=clinic.DAYS_AHEAD):
        return []

    booked = {
        when
        for (when,) in db.query(models.Appointment.appointment_time).filter(
            models.Appointment.doctor_id == doctor_id,
            models.Appointment.status == "booked",
        )
    }

    return [slot for slot in clinic.day_slots(day) if slot > clinic.now() and slot not in booked]


def next_free_slots(db: Session, doctor_id: int, day, limit=3):
    found = []
    day = max(day, clinic.now().date())
    last = clinic.now().date() + timedelta(days=clinic.DAYS_AHEAD)

    while day <= last and len(found) < limit:
        found.extend(free_slots(db, doctor_id, day))
        day += timedelta(days=1)

    return found[:limit]


def refuse_slot(db: Session, doctor_id, when, reason):
    same_day = sorted(free_slots(db, doctor_id, when.date()), key=lambda slot: abs(slot - when))[:3]
    options = sorted(same_day) or next_free_slots(db, doctor_id, when.date())
    if options:
        reason += " Free times near it: " + "; ".join(spoken(slot) for slot in options) + "."

    raise BookingError(reason)


def create_appointment(db: Session, patient_id, doctor_id, appointment_time, symptoms):
    when = parse_appointment_time(appointment_time)
    if when is None:
        raise BookingError("An appointment needs a date and time.")

    when = when.replace(second=0, microsecond=0)
    require_patient(db, patient_id)
    require_doctor(db, doctor_id)

    if when <= clinic.now():
        refuse_slot(db, doctor_id, when, f"{spoken(when)} is in the past.")

    if when.date() > clinic.now().date() + timedelta(days=clinic.DAYS_AHEAD):
        raise BookingError(f"Appointments can be booked up to {clinic.DAYS_AHEAD} days ahead.")

    if when not in clinic.day_slots(when.date()):
        refuse_slot(db, doctor_id, when, f"{spoken(when)} is not a visit time. Hours: {clinic.HOURS_TEXT}.")

    if any(
        visit.status == "booked" and visit.appointment_time == when
        for visit in list_patient_appointments(db, patient_id)
    ):
        raise BookingError(f"This patient already has an appointment booked for {spoken(when)}.")

    taken = f"Doctor {doctor_id} already has an appointment on {spoken(when)}."
    if when not in free_slots(db, doctor_id, when.date()):
        refuse_slot(db, doctor_id, when, taken)

    appointment = models.Appointment(
        patient_id=patient_id,
        doctor_id=doctor_id,
        appointment_time=when,
        symptoms=symptoms,
        status="booked",
    )
    db.add(appointment)

    try:
        return commit(db, appointment)
    except IntegrityError:
        # Someone else saved this slot between our check and our save, so the database said no.
        refuse_slot(db, doctor_id, when, taken)


def cancel_appointment(db: Session, appointment_id: int):
    appointment = (
        db.query(models.Appointment)
        .filter(models.Appointment.id == appointment_id)
        .first()
    )
    if appointment is None:
        raise BookingError(f"No appointment found with id {appointment_id}.")

    if appointment.status != "booked":
        raise BookingError(f"That appointment is already {appointment.status}.")

    appointment.status = "cancelled"

    return commit(db, appointment)


def add_medical_record(db: Session, patient_id, category, title, details=None, recorded_on=None):
    require_patient(db, patient_id)

    category = (category or "").strip().lower()
    if category not in RECORD_CATEGORIES:
        allowed = ", ".join(RECORD_CATEGORIES)
        raise BookingError(f"Unknown category {category!r}. Use one of: {allowed}.")

    if not (title or "").strip():
        raise BookingError("A medical record needs a title.")

    record = models.MedicalRecord(
        patient_id=patient_id,
        category=category,
        title=title.strip(),
        details=details,
        recorded_on=parse_datetime(recorded_on, "date") or clinic.now(),
    )
    db.add(record)

    return commit(db, record)


def list_medical_records(db: Session, patient_id, category=None):
    query = db.query(models.MedicalRecord).filter(
        models.MedicalRecord.patient_id == patient_id
    )

    if category:
        query = query.filter(models.MedicalRecord.category == category.strip().lower())

    return query.order_by(models.MedicalRecord.recorded_on.desc()).all()


def delete_medical_record(db: Session, record_id: int):
    record = (
        db.query(models.MedicalRecord)
        .filter(models.MedicalRecord.id == record_id)
        .first()
    )
    if record is None:
        raise BookingError(f"No medical record found with id {record_id}.")

    db.delete(record)
    commit(db)

    return record


def allergy_warning(db: Session, patient_id, medication, extra_allergies=()):
    titles = [record.title for record in list_medical_records(db, patient_id, "allergy")]

    return allergies.warning(medication, [*titles, *extra_allergies])


def refuse_allergy(reason):
    raise BookingError(
        f"{reason} Nothing was saved. The patient should check with their doctor or pharmacist first."
    )


def add_prescription(
    db: Session,
    patient_id,
    medication,
    dosage,
    frequency,
    doctor_id=None,
    started_on=None,
    notes=None,
    allergy_seen=False,
):
    require_patient(db, patient_id)

    if doctor_id is not None:
        require_doctor(db, doctor_id)

    if not (medication or "").strip():
        raise BookingError("A prescription needs a medication name.")

    clash = None if allergy_seen else allergy_warning(db, patient_id, medication)
    if clash:
        refuse_allergy(clash)

    prescription = models.Prescription(
        patient_id=patient_id,
        doctor_id=doctor_id,
        medication=medication.strip(),
        dosage=dosage,
        frequency=frequency,
        started_on=parse_datetime(started_on, "date") or clinic.now(),
        status="active",
        notes=notes,
    )
    db.add(prescription)

    return commit(db, prescription)


def list_prescriptions(db: Session, patient_id, active_only=False):
    query = db.query(models.Prescription).filter(
        models.Prescription.patient_id == patient_id
    )

    if active_only:
        query = query.filter(models.Prescription.status == "active")

    return query.order_by(models.Prescription.started_on.desc()).all()


def stop_prescription(db: Session, prescription_id: int, ended_on=None):
    prescription = (
        db.query(models.Prescription)
        .filter(models.Prescription.id == prescription_id)
        .first()
    )
    if prescription is None:
        raise BookingError(f"No prescription found with id {prescription_id}.")

    prescription.status = "stopped"
    prescription.ended_on = parse_datetime(ended_on, "date") or clinic.now()

    return commit(db, prescription)


def speech_keyterms(db: Session, patient_id: int, limit: int = 40):
    terms = []

    for prescription in list_prescriptions(db, patient_id):
        if prescription.medication:
            terms.append(prescription.medication)

    for record in list_medical_records(db, patient_id):
        if record.title:
            terms.append(record.title)

    seen = set()
    unique = []
    for term in terms:
        cleaned = term.strip()
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            unique.append(cleaned)

    return unique[:limit]


def describe_record(record):
    line = f"- {record.recorded_on:%Y-%m-%d} {record.title} ({record.category})"
    if record.details:
        line += f": {record.details}"

    return line


def describe_prescription(prescription):
    parts = [prescription.medication, prescription.dosage, prescription.frequency]
    label = " ".join(part for part in parts if part)

    return f"- {label} (started {prescription.started_on:%Y-%m-%d}, {prescription.status})"


def format_patient_history(db: Session, patient_id: int) -> str:
    patient = require_patient(db, patient_id)

    sections = []

    records = list_medical_records(db, patient_id)
    allergies = [record for record in records if record.category == "allergy"]
    conditions = [record for record in records if record.category != "allergy"]

    if allergies:
        sections.append(
            "Allergies:\n" + "\n".join(describe_record(record) for record in allergies)
        )

    if conditions:
        sections.append(
            "Conditions and notes:\n"
            + "\n".join(describe_record(record) for record in conditions)
        )

    prescriptions = list_prescriptions(db, patient_id)
    if prescriptions:
        sections.append(
            "Medications:\n"
            + "\n".join(describe_prescription(item) for item in prescriptions)
        )

    appointments = list_patient_appointments(db, patient_id)
    if appointments:
        sections.append(
            "Appointments:\n"
            + "\n".join(
                f"- {item.appointment_time:%Y-%m-%d %H:%M} {item.symptoms} ({item.status})"
                for item in appointments
            )
        )

    if not sections:
        return f"Nothing on record yet for {patient.name} (patient {patient_id})."

    header = f"Medical history for {patient.name} (patient {patient_id})"

    return header + "\n\n" + "\n\n".join(sections)


def get_photo(db: Session, photo_id: int):
    photo = (
        db.query(models.PhotoUpload)
        .filter(models.PhotoUpload.id == photo_id)
        .first()
    )
    if photo is None:
        raise BookingError(f"No photo found with id {photo_id}.")

    return photo


def mark_duplicates(db: Session, patient_id, medications, records):
    existing_medications = {
        (prescription.medication or "").strip().lower()
        for prescription in list_prescriptions(db, patient_id, active_only=True)
    }
    existing_records = {
        ((record.category or "").lower(), (record.title or "").strip().lower())
        for record in list_medical_records(db, patient_id)
    }

    new_allergies = [item.get("title") for item in records if item.get("category") == "allergy"]

    for item in medications:
        name = (item.get("medication") or "").strip().lower()
        item["already_on_file"] = name in existing_medications
        item["allergy_warning"] = allergy_warning(db, patient_id, item.get("medication"), new_allergies)

    for item in records:
        key = ((item.get("category") or "").lower(), (item.get("title") or "").strip().lower())
        item["already_on_file"] = key in existing_records


def photo_draft(photo, db: Session = None):
    try:
        extracted = json.loads(photo.extracted) if photo.extracted else {}
    except json.JSONDecodeError:
        extracted = {}

    medications = extracted.get("medications", [])
    records = extracted.get("records", [])

    if db is not None:
        mark_duplicates(db, photo.patient_id, medications, records)

    return {
        "id": photo.id,
        "patient_id": photo.patient_id,
        "filename": photo.filename,
        "uploaded_at": photo.uploaded_at.isoformat() if photo.uploaded_at else None,
        "status": photo.status,
        "summary": photo.summary,
        "error": photo.error,
        "medications": medications,
        "records": records,
    }


def create_photo(db: Session, patient_id, filename, content_type, stored_path):
    require_patient(db, patient_id)

    photo = models.PhotoUpload(
        patient_id=patient_id,
        filename=filename,
        content_type=content_type,
        stored_path=str(stored_path),
        status="pending",
    )
    db.add(photo)

    return commit(db, photo)


def save_extraction(db: Session, photo, extracted=None, error=None):
    photo.extracted = json.dumps(extracted) if extracted else None
    photo.summary = (extracted or {}).get("summary") or None
    photo.error = error
    photo.status = "failed" if error else "pending"

    return commit(db, photo)


def list_pending_photos(db: Session, patient_id):
    return (
        db.query(models.PhotoUpload)
        .filter(
            models.PhotoUpload.patient_id == patient_id,
            models.PhotoUpload.status == "pending",
        )
        .order_by(models.PhotoUpload.uploaded_at.desc())
        .all()
    )


def confirm_photo(db: Session, photo_id, medications=None, records=None):
    photo = get_photo(db, photo_id)

    if photo.status == "confirmed":
        raise BookingError(f"Photo {photo_id} has already been confirmed.")

    if photo.status == "discarded":
        raise BookingError(f"Photo {photo_id} was discarded.")

    draft = photo_draft(photo)
    chosen_medications = draft["medications"] if medications is None else medications
    chosen_records = draft["records"] if records is None else records

    # Checked before anything is saved, so a refusal never leaves half a photo on the record.
    new_allergies = [item.get("title") for item in chosen_records if item.get("category") == "allergy"]
    for item in chosen_medications:
        clash = allergy_warning(db, photo.patient_id, item.get("medication"), new_allergies)
        if clash and not item.get("allergy_seen"):
            refuse_allergy(clash)

    created = {"medications": [], "records": []}

    for item in chosen_records:
        record = add_medical_record(
            db,
            photo.patient_id,
            item.get("category") or "note",
            item.get("title"),
            item.get("details") or None,
        )
        created["records"].append(record.id)

    for item in chosen_medications:
        prescription = add_prescription(
            db,
            photo.patient_id,
            item.get("medication"),
            item.get("dosage") or None,
            item.get("frequency") or None,
            None,
            None,
            item.get("notes") or None,
            allergy_seen=True,
        )
        created["medications"].append(prescription.id)

    photo.status = "confirmed"
    commit(db, photo)

    return created


def discard_photo(db: Session, photo_id):
    photo = get_photo(db, photo_id)

    if photo.status == "confirmed":
        raise BookingError(f"Photo {photo_id} was already confirmed and cannot be discarded.")

    photo.status = "discarded"

    return commit(db, photo)

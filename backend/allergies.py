"""A short safety net, not a drug database: it knows a few common allergy families."""

import re

FAMILIES = {
    "penicillin": (
        "penicillin", "amoxicillin", "amoxycillin", "ampicillin", "cloxacillin", "piperacillin",
        "augmentin", "mox", "novamox", "clavam",
    ),
    "sulfa": ("sulfa", "sulpha", "sulfamethoxazole", "cotrimoxazole", "bactrim", "septran", "sulfasalazine"),
    "aspirin and similar painkillers": (
        "aspirin", "nsaid", "ibuprofen", "diclofenac", "naproxen", "ketorolac", "aceclofenac",
        "brufen", "combiflam", "ecosprin", "disprin",
    ),
}

NOT_A_MEDICINE = {"allergy", "allergic", "allergies", "drug", "drugs", "medicine", "tablet", "tablets", "reaction"}


def words(text):
    return set(re.findall(r"[a-z]+", (text or "").lower().replace("co-trimoxazole", "cotrimoxazole")))


def warning(medication, allergy_titles):
    """A sentence explaining the clash, or None if this list knows of none."""
    medicine = words(medication)

    for title in allergy_titles:
        allergy = words(title)

        if {word for word in medicine & allergy if len(word) > 3} - NOT_A_MEDICINE:
            return f"The record shows an allergy to {title}, which matches {medication}."

        for family, members in FAMILIES.items():
            if allergy & set(members) and medicine & set(members):
                return f"The record shows an allergy to {title}, and {medication} belongs to the {family} family."

    return None

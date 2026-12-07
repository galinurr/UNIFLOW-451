"""Document checklist: goals and how each required document is recognised.

A goal is built on a form from the catalogue: its items are the completed
form (slot "form") plus the form's REQUIRED_DOCUMENTS (knowledge_data.py).
SLOT_RULES says how an uploaded document is matched to an item:

    doc_types     classifier types (US3) that fit the item
    keywords      at least one must appear in the document text or file name
                  (tells a school certificate from a UNT certificate, ...)
    image_only    a photo of the person (no text to read)
    name_check    compare the name on the document with the profile name
    check_expiry  the ID must not be expired (field "expiry_date")
    max_age_days  the document must be issued recently (field "issue_date")

SAMPLE DATA: check the real requirements with the university offices.
"""

GOALS = [
    {"key": "admission", "form": "ADMISSION", "icon": "🎓", "audience": "applicant",
     "title": "Apply to the university",
     "description": "Everything the Admissions Office needs from an applicant."},
    {"key": "academic_leave", "form": "ACAD-LEAVE", "icon": "⏸", "audience": "student",
     "title": "Take academic leave",
     "description": "Pause your studies for health, military service or family reasons."},
    {"key": "dormitory", "form": "DORM", "icon": "🏠", "audience": "student",
     "title": "Get a place in the dormitory",
     "description": "Documents for the Housing Office."},
    {"key": "transfer", "form": "TRANSFER", "icon": "🔁", "audience": "student",
     "title": "Transfer to another program",
     "description": "Change your program or move from another university."},
    {"key": "military", "form": "MIL-CERT", "icon": "🪖", "audience": "student",
     "title": "Certificate for the military office",
     "description": "Confirm your studies for the military registration office."},
    {"key": "discount", "form": "DISCOUNT", "icon": "💸", "audience": "student",
     "title": "Apply for a tuition discount",
     "description": "Prove that you belong to a discount category."},
]

FORM_ITEM = {
    "label": "Completed application form",
    "hint": "Download the template — your profile data is already filled in — complete the rest, "
            "sign it and upload it (a photo or scan is fine).",
}

_MEDICAL = ["075", "086", "медицин", "medical", "health", "денсаулық", "врач", "дәрігер", "clinic",
            "поликлиник", "диагноз", "diagnos"]

SLOT_RULES = {
    "id_copy": {"doc_types": ["id_document"], "name_check": True, "check_expiry": True,
                "hint": "A photo or scan of your ID card (both sides) or passport."},
    "id_doc": {"doc_types": ["id_document"], "name_check": True, "check_expiry": True,
               "hint": "A photo or scan of your ID card (both sides) or passport."},
    "school_cert": {"doc_types": ["certificate", "transcript", "other"], "name_check": True,
                    "keywords": ["аттестат", "attestat", "school leaving", "secondary education",
                                 "среднем образовании", "орта білім", "мектеп"],
                    "hint": "School leaving certificate (attestat) with its supplement of grades."},
    "unt_cert": {"doc_types": ["certificate", "other"], "name_check": True,
                 "keywords": ["ент", "unt", "ұбт", "unified national test", "единого национального",
                              "единое национальное", "ұлттық бірыңғай"],
                 "hint": "UNT certificate with your scores."},
    "photo": {"image_only": True, "keywords": ["photo", "фото", "сурет", "3x4", "3х4"],
              "hint": "A 3×4 photo of you (JPG or PNG)."},
    "medical_cert": {"doc_types": ["certificate", "other"], "keywords": _MEDICAL, "name_check": True,
                     "max_age_days": 180,
                     "hint": "Medical certificate (form 075/u or 086/u), issued in the last 6 months."},
    "reason_proof": {"doc_types": ["certificate", "other"], "name_check": True,
                     "keywords": _MEDICAL + ["повестк", "summons", "военкомат", "әскери", "рождени",
                                             "birth", "туу туралы", "child", "ребен"],
                     "hint": "Medical report, military summons or a childcare document."},
    "transcript": {"doc_types": ["transcript"], "name_check": True,
                   "hint": "Your transcript with all grades."},
    "registration_cert": {"doc_types": ["certificate", "id_document", "other"], "name_check": True,
                          "keywords": ["приписн", "военн", "military", "әскери", "registration", "тіркеу"],
                          "hint": "Military registration certificate (copy)."},
    "category_proof": {"doc_types": ["certificate", "transcript", "other"],
                       "hint": "Family status documents or your transcript."},
}

DEFAULT_RULE = {"doc_types": ["certificate", "other"]}

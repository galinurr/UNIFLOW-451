"""Real offices: four dean's offices instead of one, the Advising Desk as an office,
routing to the dean's office of the student's faculty.

- departments.faculty: a dean's office serves the students of one faculty
- new offices DESK, DEAN-ENS, DEAN-BS, DEAN-LSS, DEAN-EH; DEAN is removed
- routing_rules.to_student_dean (department_id may be NULL then)
- requests.faculty (snapshot of the student's faculty), requests.routing_confidence

Data:
- staff without an office were the Advising desk -> they join the DESK office
- requests of DEAN -> the dean's office of the student's faculty (DESK if unknown)
- staff of DEAN -> no office (an administrator puts them in the right dean's office)
- rules and forms of DEAN -> "dean's office of the student's faculty"
- certificates and student ID cards move from the Registrar to the Advising Desk
- "General: documents" is replaced by "General: certificates" and "General: records" (flask seed)

Revision ID: 0012_offices_and_routing
Revises: 0011_staff_departments_replies
Create Date: 2026-12-05
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_offices_and_routing"
down_revision = "0011_staff_departments_replies"
branch_labels = None
depends_on = None

NEW_OFFICES = [
    ("DESK", "Advising Desk", None),
    ("DEAN-ENS", "Dean's Office — Engineering and Natural Sciences", "Faculty of Engineering and Natural Sciences"),
    ("DEAN-BS", "Dean's Office — Business School", "SDU Business School"),
    ("DEAN-LSS", "Dean's Office — Law and Social Sciences", "Faculty of Law and Social Sciences"),
    ("DEAN-EH", "Dean's Office — Education and Humanities", "Faculty of Education and Humanities"),
]


def _office(conn, code):
    return conn.execute(sa.text("SELECT id FROM departments WHERE code = :c"), {"c": code}).scalar()


def upgrade():
    op.add_column("departments", sa.Column("faculty", sa.String(120)))
    op.add_column("requests", sa.Column("faculty", sa.String(120)))
    op.add_column("requests", sa.Column("routing_confidence", sa.String(10)))
    op.create_check_constraint("ck_requests_routing_confidence", "requests",
                               "routing_confidence IS NULL OR routing_confidence IN ('high', 'medium', 'low')")
    op.add_column("routing_rules", sa.Column("to_student_dean", sa.Boolean, nullable=False,
                                             server_default=sa.text("false")))
    op.alter_column("routing_rules", "department_id", existing_type=sa.Integer, nullable=True)

    conn = op.get_bind()
    for code, name, faculty in NEW_OFFICES:
        conn.execute(sa.text("INSERT INTO departments (code, name, faculty) VALUES (:c, :n, :f) "
                             "ON CONFLICT (code) DO UPDATE SET faculty = EXCLUDED.faculty"),
                     {"c": code, "n": name, "f": faculty})
    desk = _office(conn, "DESK")
    dean = _office(conn, "DEAN")
    reg = _office(conn, "REG")

    # the old Advising desk (staff without an office) becomes the DESK office
    conn.execute(sa.text("UPDATE users SET department_id = :d WHERE role = 'staff' AND department_id IS NULL"),
                 {"d": desk})
    # requests keep the faculty of their student
    conn.execute(sa.text("UPDATE requests r SET faculty = u.faculty FROM users u WHERE u.id = r.user_id"))

    if dean is not None:
        conn.execute(sa.text(
            "UPDATE requests r SET department_id = d.id FROM departments d "
            "WHERE r.department_id = :old AND d.faculty IS NOT NULL AND lower(d.faculty) = lower(r.faculty)"),
            {"old": dean})
        conn.execute(sa.text("UPDATE requests SET department_id = :d WHERE department_id = :old"),
                     {"d": desk, "old": dean})
        conn.execute(sa.text("UPDATE users SET department_id = NULL WHERE department_id = :old"), {"old": dean})
        conn.execute(sa.text("UPDATE routing_rules SET department_id = NULL, to_student_dean = true "
                             "WHERE department_id = :old"), {"old": dean})
        conn.execute(sa.text("UPDATE university_forms SET department_id = NULL WHERE department_id = :old"),
                     {"old": dean})
        conn.execute(sa.text("DELETE FROM departments WHERE id = :old"), {"old": dean})

    if reg is not None:
        conn.execute(sa.text("UPDATE routing_rules SET department_id = :d "
                             "WHERE name IN ('Form: CERT-STUDY', 'Form: ID-DUPLICATE', 'Category: certificates')"),
                     {"d": desk})
        conn.execute(sa.text("UPDATE university_forms SET department_id = :d "
                             "WHERE code IN ('CERT-STUDY', 'ID-DUPLICATE')"), {"d": desk})
    conn.execute(sa.text("DELETE FROM routing_rules WHERE name = 'General: documents'"))

    op.create_check_constraint("ck_routing_rules_one_target", "routing_rules",
                               "(department_id IS NOT NULL) <> to_student_dean")


def downgrade():
    conn = op.get_bind()
    op.drop_constraint("ck_routing_rules_one_target", "routing_rules", type_="check")
    conn.execute(sa.text("INSERT INTO departments (code, name) VALUES ('DEAN', 'Dean''s Office') "
                         "ON CONFLICT (code) DO NOTHING"))
    dean = _office(conn, "DEAN")
    desk = _office(conn, "DESK")
    conn.execute(sa.text("UPDATE routing_rules SET department_id = :d, to_student_dean = false "
                         "WHERE to_student_dean"), {"d": dean})
    conn.execute(sa.text(
        "UPDATE requests SET department_id = :d WHERE department_id IN "
        "(SELECT id FROM departments WHERE code LIKE 'DEAN-%')"), {"d": dean})
    conn.execute(sa.text(
        "UPDATE users SET department_id = :d WHERE department_id IN "
        "(SELECT id FROM departments WHERE code LIKE 'DEAN-%')"), {"d": dean})
    if desk is not None:
        conn.execute(sa.text("UPDATE users SET department_id = NULL WHERE department_id = :d"), {"d": desk})
    conn.execute(sa.text("DELETE FROM routing_rules WHERE department_id IS NULL"))
    conn.execute(sa.text("DELETE FROM departments WHERE code LIKE 'DEAN-%'"))
    op.alter_column("routing_rules", "department_id", existing_type=sa.Integer, nullable=False)
    op.drop_column("routing_rules", "to_student_dean")
    op.drop_constraint("ck_requests_routing_confidence", "requests", type_="check")
    op.drop_column("requests", "routing_confidence")
    op.drop_column("requests", "faculty")
    op.drop_column("departments", "faculty")

"""
Main Flask application for the Hospital Management System.
"""

import logging
import os
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from flask import Flask, flash, redirect, render_template, request, url_for, session
from mysql.connector import Error
from database import get_db_connection
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY")

ALLOWED_GENDERS = {"Male", "Female", "Other"}
ALLOWED_APPOINTMENT_STATUSES = {"Scheduled", "Completed", "Cancelled"}
ALLOWED_ADMISSION_STATUSES = {"Admitted", "Discharged"}
ALLOWED_PAYMENT_STATUSES = {"Pending", "Partial", "Paid"}
ZERO_MONEY = Decimal("0.00")
MAX_MONEY = Decimal("99999999.99")
MONEY_QUANT = Decimal("0.01")
PHONE_PATTERN = re.compile(r"^[0-9+\-\s()]{7,15}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("FLASK_ENV") == "production"
)
@app.before_request
def require_login():
    allowed_endpoints = {"login", "static"}

    if request.endpoint in allowed_endpoints:
        return None

    if "user_id" not in session:
        return redirect(url_for("login"))

def format_date_value(value, with_time=False):
    """Format a MySQL DATE or DATETIME value into a readable string."""
    if hasattr(value, "strftime"):
        return value.strftime("%d %b %Y, %I:%M %p" if with_time else "%d %b %Y")
    if value is not None:
        return str(value)
    return "Not Provided"


def calculate_age(dob):
    """Calculate age in years from a date/datetime object or YYYY-MM-DD string."""
    if dob is None:
        return None
    if isinstance(dob, datetime):
        dob = dob.date()
    elif isinstance(dob, str):
        try:
            dob = datetime.strptime(dob, "%Y-%m-%d").date()
        except ValueError:
            return None
    today = date.today()
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def fetch_patients(cursor, search_query=""):
    """Fetch patient records from MySQL, optionally filtered by name or phone."""
    base_query = (
        "SELECT patient_id, patient_name, date_of_birth, gender, phone, email, address "
        "FROM patient "
    )
    if search_query:
        like_term = f"%{search_query}%"
        cursor.execute(
            base_query + "WHERE patient_name LIKE %s OR phone LIKE %s ORDER BY patient_id DESC;",
            (like_term, like_term),
        )
    else:
        cursor.execute(base_query + "ORDER BY patient_id DESC;")

    rows = cursor.fetchall()
    for row in rows:
        dob = row.get("date_of_birth")
        row["formatted_dob"] = format_date_value(dob)
        if hasattr(dob, "strftime"):
            row["date_of_birth"] = dob.strftime("%Y-%m-%d")
    return rows


def validate_contact_fields(phone, email, errors):
    """Validate phone number and optional email address, appending any errors."""
    digits_only = re.sub(r"\D", "", phone)
    if not phone:
        errors.append("Phone number is required.")
    elif len(phone) > 15 or not PHONE_PATTERN.match(phone) or len(digits_only) < 7:
        errors.append("Phone number must be 7 to 15 characters with valid digits.")

    if email:
        if len(email) > 100:
            errors.append("Email address must be 100 characters or fewer.")
        elif not EMAIL_PATTERN.match(email):
            errors.append("Please enter a valid email address.")


def validate_patient_form(form):
    """Validate and clean patient registration/edit form inputs."""
    patient_name = (form.get("patient_name") or "").strip()
    dob_str = (form.get("date_of_birth") or "").strip()
    gender = (form.get("gender") or "").strip()
    phone = (form.get("phone") or "").strip()
    email = (form.get("email") or "").strip()
    address = (form.get("address") or "").strip()

    errors = []

    if not patient_name:
        errors.append("Patient name is required.")
    elif len(patient_name) > 100:
        errors.append("Patient name must be 100 characters or fewer.")

    if not dob_str:
        errors.append("Date of birth is required.")
    else:
        try:
            parsed_dob = datetime.strptime(dob_str, "%Y-%m-%d").date()
            if parsed_dob > date.today():
                errors.append("Date of birth cannot be in the future.")
            elif parsed_dob < date(1900, 1, 1):
                errors.append("Please enter a valid date of birth after 1900.")
        except ValueError:
            errors.append("Date of birth must be a valid date (YYYY-MM-DD).")

    if not gender:
        errors.append("Gender is required.")
    elif gender not in ALLOWED_GENDERS:
        errors.append("Gender must be Male, Female, or Other.")

    validate_contact_fields(phone, email, errors)

    if len(address) > 255:
        errors.append("Address must be 255 characters or fewer.")

    cleaned = {
        "patient_name": patient_name,
        "date_of_birth": dob_str,
        "gender": gender,
        "phone": phone,
        "email": email if email else None,
        "address": address if address else None,
    }
    return cleaned, errors


def fetch_departments(cursor):
    """Fetch all departments sorted by name for doctor dropdowns."""
    cursor.execute(
        "SELECT dept_id, dept_name, location FROM department ORDER BY dept_name ASC;"
    )
    return cursor.fetchall()


def fetch_departments_with_counts(cursor, search_query=""):
    """Fetch departments with assigned doctor counts via LEFT JOIN."""
    base_query = (
        "SELECT "
        "dept.dept_id, dept.dept_name, dept.location, "
        "COUNT(d.doctor_id) AS doctor_count "
        "FROM department AS dept "
        "LEFT JOIN doctor AS d ON dept.dept_id = d.dept_id "
    )
    if search_query:
        like_term = f"%{search_query}%"
        cursor.execute(
            base_query
            + "WHERE dept.dept_name LIKE %s OR dept.location LIKE %s "
            + "GROUP BY dept.dept_id, dept.dept_name, dept.location "
            + "ORDER BY dept.dept_id DESC;",
            (like_term, like_term),
        )
    else:
        cursor.execute(
            base_query
            + "GROUP BY dept.dept_id, dept.dept_name, dept.location "
            + "ORDER BY dept.dept_id DESC;"
        )
    return cursor.fetchall()


def validate_department_form(form, cursor, exclude_dept_id=None):
    """Validate department fields and enforce case-insensitive unique department names."""
    dept_name = (form.get("dept_name") or "").strip()
    location = (form.get("location") or "").strip()

    errors = []

    if not dept_name:
        errors.append("Department name is required.")
    elif len(dept_name) > 100:
        errors.append("Department name must be 100 characters or fewer.")
    else:
        if exclude_dept_id is not None:
            cursor.execute(
                "SELECT dept_id FROM department WHERE LOWER(dept_name) = LOWER(%s) AND dept_id != %s;",
                (dept_name, exclude_dept_id),
            )
        else:
            cursor.execute(
                "SELECT dept_id FROM department WHERE LOWER(dept_name) = LOWER(%s);",
                (dept_name,),
            )
        if cursor.fetchone() is not None:
            errors.append(f"Department '{dept_name}' already exists.")

    if not location:
        errors.append("Location is required.")
    elif len(location) > 100:
        errors.append("Location must be 100 characters or fewer.")

    cleaned = {
        "dept_name": dept_name,
        "location": location,
    }
    return cleaned, errors


def fetch_doctors(cursor, search_query=""):
    """Fetch doctor records joined with department details, filtered by name or specialty."""
    base_query = (
        "SELECT "
        "d.doctor_id, d.doctor_name, d.specialty, d.phone, d.email, d.dept_id, "
        "dept.dept_name, dept.location "
        "FROM doctor AS d "
        "LEFT JOIN department AS dept ON d.dept_id = dept.dept_id "
    )
    if search_query:
        like_term = f"%{search_query}%"
        cursor.execute(
            base_query + "WHERE d.doctor_name LIKE %s OR d.specialty LIKE %s ORDER BY d.doctor_id DESC;",
            (like_term, like_term),
        )
    else:
        cursor.execute(base_query + "ORDER BY d.doctor_id DESC;")
    return cursor.fetchall()


def validate_doctor_form(form, cursor):
    """Validate and clean doctor registration/edit form inputs."""
    doctor_name = (form.get("doctor_name") or "").strip()
    specialty = (form.get("specialty") or "").strip()
    phone = (form.get("phone") or "").strip()
    email = (form.get("email") or "").strip()
    dept_id_raw = (form.get("dept_id") or "").strip()

    errors = []

    if not doctor_name:
        errors.append("Doctor name is required.")
    elif len(doctor_name) > 100:
        errors.append("Doctor name must be 100 characters or fewer.")

    if not specialty:
        errors.append("Specialty is required.")
    elif len(specialty) > 100:
        errors.append("Specialty must be 100 characters or fewer.")

    validate_contact_fields(phone, email, errors)

    dept_id = None
    if not dept_id_raw:
        errors.append("Department is required.")
    else:
        try:
            dept_id = int(dept_id_raw)
            cursor.execute(
                "SELECT dept_id FROM department WHERE dept_id = %s;",
                (dept_id,),
            )
            if cursor.fetchone() is None:
                errors.append("Selected department does not exist.")
        except ValueError:
            errors.append("Please select a valid department.")

    cleaned = {
        "doctor_name": doctor_name,
        "specialty": specialty,
        "phone": phone,
        "email": email if email else None,
        "dept_id": dept_id,
    }
    return cleaned, errors


def fetch_appointment_dropdowns(cursor):
    """Fetch patient and doctor lists for appointment booking dropdowns."""
    cursor.execute(
        "SELECT patient_id, patient_name, phone FROM patient ORDER BY patient_name ASC;"
    )
    patients_dropdown = cursor.fetchall()

    cursor.execute(
        "SELECT doctor_id, doctor_name, specialty FROM doctor ORDER BY doctor_name ASC;"
    )
    doctors_dropdown = cursor.fetchall()

    return patients_dropdown, doctors_dropdown


def fetch_appointments(cursor, search_query="", status_filter="all"):
    """Fetch appointments joined with patient and doctor names, with optional filters."""
    query = (
        "SELECT "
        "a.appointment_id, a.patient_id, p.patient_name, "
        "a.doctor_id, d.doctor_name, d.specialty, "
        "a.appointment_date, a.reason, a.status "
        "FROM appointment AS a "
        "INNER JOIN patient AS p ON a.patient_id = p.patient_id "
        "INNER JOIN doctor AS d ON a.doctor_id = d.doctor_id "
    )
    conditions = []
    params = []

    if search_query:
        like_term = f"%{search_query}%"
        conditions.append("(p.patient_name LIKE %s OR d.doctor_name LIKE %s)")
        params.extend([like_term, like_term])

    if status_filter in ALLOWED_APPOINTMENT_STATUSES:
        conditions.append("a.status = %s")
        params.append(status_filter)

    if conditions:
        query += "WHERE " + " AND ".join(conditions) + " "

    query += "ORDER BY a.appointment_date DESC, a.appointment_id DESC;"
    cursor.execute(query, tuple(params))

    rows = cursor.fetchall()
    for row in rows:
        row["formatted_date"] = format_date_value(
            row.get("appointment_date"), with_time=True
        )
    return rows


def validate_appointment_form(form, cursor):
    """Validate and clean appointment booking form inputs."""
    patient_id_raw = (form.get("patient_id") or "").strip()
    doctor_id_raw = (form.get("doctor_id") or "").strip()
    appt_date_raw = (form.get("appointment_date") or "").strip()
    reason = (form.get("reason") or "").strip()
    status = (form.get("status") or "Scheduled").strip()

    errors = []

    patient_id = None
    if not patient_id_raw:
        errors.append("Patient selection is required.")
    else:
        try:
            patient_id = int(patient_id_raw)
            cursor.execute(
                "SELECT patient_id FROM patient WHERE patient_id = %s;",
                (patient_id,),
            )
            if cursor.fetchone() is None:
                errors.append("Selected patient does not exist.")
        except ValueError:
            errors.append("Please select a valid patient.")

    doctor_id = None
    if not doctor_id_raw:
        errors.append("Doctor selection is required.")
    else:
        try:
            doctor_id = int(doctor_id_raw)
            cursor.execute(
                "SELECT doctor_id FROM doctor WHERE doctor_id = %s;",
                (doctor_id,),
            )
            if cursor.fetchone() is None:
                errors.append("Selected doctor does not exist.")
        except ValueError:
            errors.append("Please select a valid doctor.")

    formatted_mysql_dt = None
    if not appt_date_raw:
        errors.append("Appointment date and time are required.")
    else:
        parsed_dt = None
        for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed_dt = datetime.strptime(appt_date_raw, fmt)
                break
            except ValueError:
                continue
        if parsed_dt is None:
            errors.append("Please enter a valid appointment date and time.")
        else:
            formatted_mysql_dt = parsed_dt.strftime("%Y-%m-%d %H:%M:%S")

    if not reason:
        errors.append("Appointment reason is required.")
    elif len(reason) > 255:
        errors.append("Appointment reason must be 255 characters or fewer.")

    if status not in ALLOWED_APPOINTMENT_STATUSES:
        errors.append("Status must be Scheduled, Completed, or Cancelled.")

    cleaned = {
        "patient_id": patient_id,
        "doctor_id": doctor_id,
        "appointment_date": formatted_mysql_dt,
        "reason": reason,
        "status": status,
    }
    return cleaned, errors


def to_date_obj(value):
    """Convert a MySQL DATE, DATETIME, or YYYY-MM-DD string to a date object."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            return None
    return None


def fetch_patients_dropdown(cursor):
    """Fetch patient IDs, names, and phones ordered by name for dropdowns."""
    cursor.execute(
        "SELECT patient_id, patient_name, phone FROM patient ORDER BY patient_name ASC;"
    )
    return cursor.fetchall()


def fetch_admissions(cursor, search_query="", status_filter="all"):
    """Fetch admissions joined with patient names, with optional search and status filter."""
    query = (
        "SELECT "
        "adm.admission_id, adm.patient_id, p.patient_name, "
        "adm.ward, adm.bed_number, adm.admit_date, adm.discharge_date, adm.status "
        "FROM admission AS adm "
        "INNER JOIN patient AS p ON adm.patient_id = p.patient_id "
    )
    conditions = []
    params = []

    if search_query:
        like_term = f"%{search_query}%"
        conditions.append("(p.patient_name LIKE %s OR adm.bed_number LIKE %s)")
        params.extend([like_term, like_term])

    if status_filter in ALLOWED_ADMISSION_STATUSES:
        conditions.append("adm.status = %s")
        params.append(status_filter)

    if conditions:
        query += "WHERE " + " AND ".join(conditions) + " "

    query += "ORDER BY adm.admit_date DESC, adm.admission_id DESC;"
    cursor.execute(query, tuple(params))

    rows = cursor.fetchall()
    for row in rows:
        admit_dt = row.get("admit_date")
        discharge_dt = row.get("discharge_date")
        row["formatted_admit_date"] = format_date_value(admit_dt)
        row["formatted_discharge_date"] = (
            format_date_value(discharge_dt) if discharge_dt is not None else "—"
        )
        row["admit_date_iso"] = (
            admit_dt.strftime("%Y-%m-%d")
            if hasattr(admit_dt, "strftime")
            else (str(admit_dt) if admit_dt is not None else "")
        )
        row["discharge_date_iso"] = (
            discharge_dt.strftime("%Y-%m-%d")
            if hasattr(discharge_dt, "strftime")
            else (str(discharge_dt) if discharge_dt is not None else "")
        )
    return rows


def validate_admission_form(form, cursor):
    """Validate and clean new patient admission inputs."""
    patient_id_raw = (form.get("patient_id") or "").strip()
    ward = (form.get("ward") or "").strip()
    bed_number = (form.get("bed_number") or "").strip()
    admit_date_raw = (form.get("admit_date") or "").strip()
    discharge_date_raw = (form.get("discharge_date") or "").strip()
    status = (form.get("status") or "Admitted").strip()

    errors = []

    patient_id = None
    if not patient_id_raw:
        errors.append("Patient selection is required.")
    else:
        try:
            patient_id = int(patient_id_raw)
            cursor.execute(
                "SELECT patient_id FROM patient WHERE patient_id = %s;",
                (patient_id,),
            )
            if cursor.fetchone() is None:
                errors.append("Selected patient does not exist.")
        except ValueError:
            errors.append("Please select a valid patient.")

    if not ward:
        errors.append("Ward is required.")
    elif len(ward) > 100:
        errors.append("Ward must be 100 characters or fewer.")

    if not bed_number:
        errors.append("Bed number is required.")
    elif len(bed_number) > 20:
        errors.append("Bed number must be 20 characters or fewer.")

    parsed_admit = None
    if not admit_date_raw:
        errors.append("Admission date is required.")
    else:
        parsed_admit = to_date_obj(admit_date_raw)
        if parsed_admit is None:
            errors.append("Admission date must be a valid date (YYYY-MM-DD).")

    if status not in ALLOWED_ADMISSION_STATUSES:
        errors.append("Status must be Admitted or Discharged.")

    cleaned_discharge_date = None
    if status == "Admitted":
        if discharge_date_raw:
            errors.append("Discharge date must be empty when status is Admitted.")
        cleaned_discharge_date = None
    elif status == "Discharged":
        if not discharge_date_raw:
            errors.append("Discharge date is required when status is Discharged.")
        else:
            parsed_discharge = to_date_obj(discharge_date_raw)
            if parsed_discharge is None:
                errors.append("Discharge date must be a valid date (YYYY-MM-DD).")
            elif parsed_admit is not None and parsed_discharge < parsed_admit:
                errors.append("Discharge date must be on or after the admission date.")
            else:
                cleaned_discharge_date = discharge_date_raw

    cleaned = {
        "patient_id": patient_id,
        "ward": ward,
        "bed_number": bed_number,
        "admit_date": admit_date_raw,
        "discharge_date": cleaned_discharge_date,
        "status": status,
    }
    return cleaned, errors


def to_decimal(value):
    """Convert a MySQL DECIMAL, int, float, or string value to quantized Decimal."""
    if value is None:
        return ZERO_MONEY
    if isinstance(value, Decimal):
        return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    return Decimal(str(value)).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def parse_money_input(raw_value, field_label, errors, allow_blank_zero=False):
    """Parse a non-negative monetary input into quantized Decimal."""
    text = (raw_value or "").strip()
    if not text:
        if allow_blank_zero:
            return ZERO_MONEY
        errors.append(f"{field_label} is required.")
        return None
    try:
        amount = Decimal(text)
    except InvalidOperation:
        errors.append(f"{field_label} must be a valid number.")
        return None

    if not amount.is_finite():
        errors.append(f"{field_label} must be a finite number.")
        return None
    if amount < ZERO_MONEY:
        errors.append(f"{field_label} cannot be negative.")
        return None

    quantized = amount.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)
    if quantized > MAX_MONEY:
        errors.append(f"{field_label} exceeds the maximum allowed amount.")
        return None
    return quantized


def derive_payment_status(total_amount, amount_paid):
    """Derive payment_status automatically from total_amount and amount_paid."""
    total = to_decimal(total_amount)
    paid = to_decimal(amount_paid)

    if total <= ZERO_MONEY or paid <= ZERO_MONEY:
        return "Pending"
    if paid < total:
        return "Partial"
    return "Paid"


def fetch_bills(cursor, search_query="", status_filter="all"):
    """Fetch bills joined with patient names, plus computed pending balances."""
    query = (
        "SELECT "
        "b.bill_id, b.patient_id, p.patient_name, b.bill_date, "
        "b.consultation_fee, b.service_charge, b.total_amount, "
        "b.amount_paid, b.payment_status "
        "FROM bill AS b "
        "INNER JOIN patient AS p ON b.patient_id = p.patient_id "
    )
    conditions = []
    params = []

    if search_query:
        name_like = f"%{search_query}%"
        id_term = search_query.lstrip("#")
        id_like = f"%{id_term}%" if id_term else f"%{search_query}%"
        conditions.append("(p.patient_name LIKE %s OR CAST(b.bill_id AS CHAR) LIKE %s)")
        params.extend([name_like, id_like])

    if status_filter in ALLOWED_PAYMENT_STATUSES:
        conditions.append("b.payment_status = %s")
        params.append(status_filter)

    if conditions:
        query += "WHERE " + " AND ".join(conditions) + " "

    query += "ORDER BY b.bill_date DESC, b.bill_id DESC;"
    cursor.execute(query, tuple(params))

    rows = cursor.fetchall()
    for row in rows:
        bill_dt = row.get("bill_date")
        row["formatted_bill_date"] = format_date_value(bill_dt)

        consultation = to_decimal(row.get("consultation_fee"))
        service = to_decimal(row.get("service_charge"))
        total = to_decimal(row.get("total_amount"))
        paid = to_decimal(row.get("amount_paid"))
        balance = (total - paid).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)

        row["consultation_fee_str"] = f"{consultation:.2f}"
        row["service_charge_str"] = f"{service:.2f}"
        row["total_amount_str"] = f"{total:.2f}"
        row["amount_paid_str"] = f"{paid:.2f}"
        row["balance_num"] = balance
        row["balance_str"] = f"{balance:.2f}"
    return rows


def validate_bill_form(form, cursor):
    """Validate bill form inputs, compute total_amount, and derive payment_status."""
    patient_id_raw = (form.get("patient_id") or "").strip()
    bill_date_raw = (form.get("bill_date") or "").strip()

    errors = []

    patient_id = None
    if not patient_id_raw:
        errors.append("Patient selection is required.")
    else:
        try:
            patient_id = int(patient_id_raw)
            cursor.execute(
                "SELECT patient_id FROM patient WHERE patient_id = %s;",
                (patient_id,),
            )
            if cursor.fetchone() is None:
                errors.append("Selected patient does not exist.")
        except ValueError:
            errors.append("Please select a valid patient.")

    if not bill_date_raw:
        errors.append("Bill date is required.")
    elif to_date_obj(bill_date_raw) is None:
        errors.append("Bill date must be a valid date (YYYY-MM-DD).")

    consultation_fee = parse_money_input(
        form.get("consultation_fee"), "Consultation fee", errors
    )
    service_charge = parse_money_input(
        form.get("service_charge"), "Service charge", errors
    )
    amount_paid = parse_money_input(
        form.get("amount_paid"), "Amount paid", errors, allow_blank_zero=True
    )

    total_amount = ZERO_MONEY
    payment_status = "Pending"
    if consultation_fee is not None and service_charge is not None:
        total_amount = (consultation_fee + service_charge).quantize(
            MONEY_QUANT, rounding=ROUND_HALF_UP
        )
        if total_amount <= ZERO_MONEY:
            errors.append("Total bill amount must be greater than 0.00.")
        elif total_amount > MAX_MONEY:
            if amount_paid > total_amount:
                errors.append(
                    f"Amount paid ({amount_paid:.2f}) cannot exceed total amount ({total_amount:.2f})."
                )
            else:
                payment_status = derive_payment_status(total_amount, amount_paid)

    cleaned = {
        "patient_id": patient_id,
        "bill_date": bill_date_raw,
        "consultation_fee": consultation_fee,
        "service_charge": service_charge,
        "total_amount": total_amount,
        "amount_paid": amount_paid,
        "payment_status": payment_status,
    }
    return cleaned, errors

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        selected_role = request.form.get("role", "").strip().lower()

        connection = get_db_connection()
        if connection is None:
            flash("Database connection failed.", "error")
            return render_template("login.html")

        cursor = None
        try:
            cursor = connection.cursor(dictionary=True)
            cursor.execute(
                "SELECT user_id, username, password_hash, role "
                "FROM users WHERE username = %s",
                (username,)
            )
            user = cursor.fetchone()

            if (
                user
                and check_password_hash(user["password_hash"], password)
                and user["role"] == selected_role
            ):
                session.clear()
                session["user_id"] = user["user_id"]
                session["username"] = user["username"]
                session["role"] = user["role"]
                return redirect(url_for("home"))

            flash("Invalid username, password, or role.", "error")

        except Error:
            logger.exception("Login database error.")
            flash("Login failed. Please try again.", "error")

        finally:
            if cursor is not None:
                cursor.close()
            if connection.is_connected():
                connection.close()

    return render_template("login.html")
@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out successfully.", "success")
    return redirect(url_for("login"))
@app.route("/")
def home():
    """Render the main dashboard using live statistics and recent appointments from MySQL."""
    connection = get_db_connection()
    if connection is None:
        logger.error("Dashboard request failed: get_db_connection() returned None.")
        return (
            render_template(
                "dashboard.html",
                stats=None,
                recent_appointments=[],
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS total FROM patient;")
        total_patients = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM doctor;")
        total_doctors = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM appointment;")
        total_appointments = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM admission;")
        total_admissions = cursor.fetchone()["total"]

        stats = {
            "total_patients": total_patients,
            "total_doctors": total_doctors,
            "total_appointments": total_appointments,
            "total_admissions": total_admissions,
        }

        cursor.execute(
            """
            SELECT
                a.appointment_id,
                p.patient_name,
                d.doctor_name,
                d.specialty,
                a.appointment_date,
                a.reason,
                a.status
            FROM appointment AS a
            INNER JOIN patient AS p ON a.patient_id = p.patient_id
            INNER JOIN doctor AS d ON a.doctor_id = d.doctor_id
            ORDER BY a.appointment_date DESC
            LIMIT 5;
            """
        )
        recent_appointments = cursor.fetchall()

        for row in recent_appointments:
            row["formatted_date"] = format_date_value(
                row.get("appointment_date"), with_time=True
            )

        return render_template(
            "dashboard.html",
            stats=stats,
            recent_appointments=recent_appointments,
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in home(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "dashboard.html",
                stats=None,
                recent_appointments=[],
                db_connected=False,
                db_error=(
                    "Connected to MySQL, but failed to load dashboard data. "
                    "Please check the terminal logs for details."
                ),
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/patients", methods=["GET"])
def patients():
    """Display all patients, handle name/phone search, and load edit mode when requested."""
    search_query = request.args.get("q", "").strip()
    edit_id = request.args.get("edit", type=int)

    connection = get_db_connection()
    if connection is None:
        return (
            render_template(
                "patients.html",
                patients_list=[],
                search_query=search_query,
                edit_patient=None,
                form_data=None,
                form_errors=[],
                today_iso=date.today().isoformat(),
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        patients_list = fetch_patients(cursor, search_query)

        edit_patient_row = None
        if edit_id is not None:
            cursor.execute(
                """
                SELECT patient_id, patient_name, date_of_birth, gender, phone, email, address
                FROM patient
                WHERE patient_id = %s;
                """,
                (edit_id,),
            )
            edit_patient_row = cursor.fetchone()
            if edit_patient_row is None:
                flash(f"Patient #{edit_id} was not found.", "error")
            elif hasattr(edit_patient_row.get("date_of_birth"), "strftime"):
                edit_patient_row["date_of_birth"] = edit_patient_row[
                    "date_of_birth"
                ].strftime("%Y-%m-%d")

        return render_template(
            "patients.html",
            patients_list=patients_list,
            search_query=search_query,
            edit_patient=edit_patient_row,
            form_data=None,
            form_errors=[],
            today_iso=date.today().isoformat(),
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in patients(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "patients.html",
                patients_list=[],
                search_query=search_query,
                edit_patient=None,
                form_data=None,
                form_errors=[],
                today_iso=date.today().isoformat(),
                db_connected=False,
                db_error="Failed to load patient records. Please check the terminal logs.",
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/patients/add", methods=["POST"])
def add_patient():
    """Validate and insert a new patient record using parameterized SQL."""
    cleaned, errors = validate_patient_form(request.form)

    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to save the patient record.", "error")
        return redirect(url_for("patients"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        if errors:
            patients_list = fetch_patients(cursor)
            return (
                render_template(
                    "patients.html",
                    patients_list=patients_list,
                    search_query="",
                    edit_patient=None,
                    form_data=request.form,
                    form_errors=errors,
                    today_iso=date.today().isoformat(),
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            INSERT INTO patient (patient_name, date_of_birth, gender, phone, email, address)
            VALUES (%s, %s, %s, %s, %s, %s);
            """,
            (
                cleaned["patient_name"],
                cleaned["date_of_birth"],
                cleaned["gender"],
                cleaned["phone"],
                cleaned["email"],
                cleaned["address"],
            ),
        )
        connection.commit()
        new_id = cursor.lastrowid
        logger.info("Registered new patient ID=%s", new_id)
        flash(
            f"Patient '{cleaned['patient_name']}' registered successfully (ID #{new_id}).",
            "success",
        )
        return redirect(url_for("patients"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in add_patient(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while registering the patient. Please check logs.", "error")
        return redirect(url_for("patients"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/patients/edit/<int:patient_id>", methods=["POST"])
def edit_patient(patient_id):
    """Validate and update an existing patient record using parameterized SQL."""
    cleaned, errors = validate_patient_form(request.form)

    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to update the patient record.", "error")
        return redirect(url_for("patients"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT patient_id FROM patient WHERE patient_id = %s;",
            (patient_id,),
        )
        if cursor.fetchone() is None:
            flash(f"Patient #{patient_id} was not found.", "error")
            return redirect(url_for("patients"))

        if errors:
            patients_list = fetch_patients(cursor)
            return (
                render_template(
                    "patients.html",
                    patients_list=patients_list,
                    search_query="",
                    edit_patient={"patient_id": patient_id},
                    form_data=request.form,
                    form_errors=errors,
                    today_iso=date.today().isoformat(),
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            UPDATE patient
            SET patient_name = %s,
                date_of_birth = %s,
                gender = %s,
                phone = %s,
                email = %s,
                address = %s
            WHERE patient_id = %s;
            """,
            (
                cleaned["patient_name"],
                cleaned["date_of_birth"],
                cleaned["gender"],
                cleaned["phone"],
                cleaned["email"],
                cleaned["address"],
                patient_id,
            ),
        )
        connection.commit()
        logger.info("Updated patient ID=%s", patient_id)
        flash(
            f"Patient #{patient_id} ('{cleaned['patient_name']}') updated successfully.",
            "success",
        )
        return redirect(url_for("patients"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in edit_patient(%s): errno=%s sqlstate=%s msg=%s",
            patient_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while updating the patient. Please check logs.", "error")
        return redirect(url_for("patients"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/patients/<int:patient_id>", methods=["GET"])
def patient_detail(patient_id):
    """Display full details and related read-only hospital records for one patient."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to load patient details.", "error")
        return redirect(url_for("patients"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT patient_id, patient_name, date_of_birth, gender, phone, email, address
            FROM patient
            WHERE patient_id = %s;
            """,
            (patient_id,),
        )
        patient = cursor.fetchone()
        if patient is None:
            flash(f"Patient #{patient_id} was not found.", "error")
            return redirect(url_for("patients"))

        dob = patient.get("date_of_birth")
        patient["formatted_dob"] = format_date_value(dob)
        patient["age"] = calculate_age(dob)

        cursor.execute(
            """
            SELECT
                a.appointment_id,
                d.doctor_name,
                d.specialty,
                a.appointment_date,
                a.reason,
                a.status
            FROM appointment AS a
            INNER JOIN doctor AS d ON a.doctor_id = d.doctor_id
            WHERE a.patient_id = %s
            ORDER BY a.appointment_date DESC;
            """,
            (patient_id,),
        )
        appointments = cursor.fetchall()
        for appt in appointments:
            appt["formatted_date"] = format_date_value(
                appt.get("appointment_date"), with_time=True
            )

        cursor.execute(
            """
            SELECT admission_id, ward, bed_number, admit_date, discharge_date, status
            FROM admission
            WHERE patient_id = %s
            ORDER BY admit_date DESC;
            """,
            (patient_id,),
        )
        admissions = cursor.fetchall()
        for adm in admissions:
            adm["formatted_admit_date"] = format_date_value(adm.get("admit_date"))

        cursor.execute(
            """
            SELECT bill_id, bill_date, total_amount, amount_paid, payment_status
            FROM bill
            WHERE patient_id = %s
            ORDER BY bill_date DESC;
            """,
            (patient_id,),
        )
        bills = cursor.fetchall()
        for bill in bills:
            bill["formatted_bill_date"] = format_date_value(bill.get("bill_date"))

        return render_template(
            "patient_detail.html",
            patient=patient,
            appointments=appointments,
            admissions=admissions,
            bills=bills,
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in patient_detail(%s): errno=%s sqlstate=%s msg=%s",
            patient_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Failed to load patient details. Please check the terminal logs.", "error")
        return redirect(url_for("patients"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/doctors", methods=["GET"])
def doctors():
    """Display all doctors joined with departments, handle search, and load edit mode."""
    search_query = request.args.get("q", "").strip()
    edit_id = request.args.get("edit", type=int)

    connection = get_db_connection()
    if connection is None:
        return (
            render_template(
                "doctors.html",
                doctors_list=[],
                departments=[],
                search_query=search_query,
                edit_doctor=None,
                form_data=None,
                form_errors=[],
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        departments = fetch_departments(cursor)
        doctors_list = fetch_doctors(cursor, search_query)

        edit_doctor_row = None
        if edit_id is not None:
            cursor.execute(
                """
                SELECT doctor_id, doctor_name, specialty, phone, email, dept_id
                FROM doctor
                WHERE doctor_id = %s;
                """,
                (edit_id,),
            )
            edit_doctor_row = cursor.fetchone()
            if edit_doctor_row is None:
                flash(f"Doctor #{edit_id} was not found.", "error")

        return render_template(
            "doctors.html",
            doctors_list=doctors_list,
            departments=departments,
            search_query=search_query,
            edit_doctor=edit_doctor_row,
            form_data=None,
            form_errors=[],
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in doctors(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "doctors.html",
                doctors_list=[],
                departments=[],
                search_query=search_query,
                edit_doctor=None,
                form_data=None,
                form_errors=[],
                db_connected=False,
                db_error="Failed to load doctor records. Please check the terminal logs.",
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/doctors/add", methods=["POST"])
def add_doctor():
    """Validate and insert a new doctor record using parameterized SQL."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to save the doctor record.", "error")
        return redirect(url_for("doctors"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cleaned, errors = validate_doctor_form(request.form, cursor)

        if errors:
            departments = fetch_departments(cursor)
            doctors_list = fetch_doctors(cursor)
            return (
                render_template(
                    "doctors.html",
                    doctors_list=doctors_list,
                    departments=departments,
                    search_query="",
                    edit_doctor=None,
                    form_data=request.form,
                    form_errors=errors,
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            INSERT INTO doctor (doctor_name, specialty, phone, email, dept_id)
            VALUES (%s, %s, %s, %s, %s);
            """,
            (
                cleaned["doctor_name"],
                cleaned["specialty"],
                cleaned["phone"],
                cleaned["email"],
                cleaned["dept_id"],
            ),
        )
        connection.commit()
        new_id = cursor.lastrowid
        logger.info("Registered new doctor ID=%s", new_id)
        flash(
            f"Doctor '{cleaned['doctor_name']}' registered successfully (ID #{new_id}).",
            "success",
        )
        return redirect(url_for("doctors"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in add_doctor(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while registering the doctor. Please check logs.", "error")
        return redirect(url_for("doctors"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/doctors/edit/<int:doctor_id>", methods=["POST"])
def edit_doctor(doctor_id):
    """Validate and update an existing doctor record using parameterized SQL."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to update the doctor record.", "error")
        return redirect(url_for("doctors"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT doctor_id FROM doctor WHERE doctor_id = %s;",
            (doctor_id,),
        )
        if cursor.fetchone() is None:
            flash(f"Doctor #{doctor_id} was not found.", "error")
            return redirect(url_for("doctors"))

        cleaned, errors = validate_doctor_form(request.form, cursor)

        if errors:
            departments = fetch_departments(cursor)
            doctors_list = fetch_doctors(cursor)
            return (
                render_template(
                    "doctors.html",
                    doctors_list=doctors_list,
                    departments=departments,
                    search_query="",
                    edit_doctor={"doctor_id": doctor_id},
                    form_data=request.form,
                    form_errors=errors,
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            UPDATE doctor
            SET doctor_name = %s,
                specialty = %s,
                phone = %s,
                email = %s,
                dept_id = %s
            WHERE doctor_id = %s;
            """,
            (
                cleaned["doctor_name"],
                cleaned["specialty"],
                cleaned["phone"],
                cleaned["email"],
                cleaned["dept_id"],
                doctor_id,
            ),
        )
        connection.commit()
        logger.info("Updated doctor ID=%s", doctor_id)
        flash(
            f"Doctor #{doctor_id} ('{cleaned['doctor_name']}') updated successfully.",
            "success",
        )
        return redirect(url_for("doctors"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in edit_doctor(%s): errno=%s sqlstate=%s msg=%s",
            doctor_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while updating the doctor. Please check logs.", "error")
        return redirect(url_for("doctors"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/appointments", methods=["GET"])
def appointments():
    """Display all appointments with search, status filtering, and booking form."""
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip()
    if status_filter not in ALLOWED_APPOINTMENT_STATUSES:
        status_filter = "all"

    connection = get_db_connection()
    if connection is None:
        return (
            render_template(
                "appointments.html",
                appointments_list=[],
                patients_dropdown=[],
                doctors_dropdown=[],
                search_query=search_query,
                status_filter=status_filter,
                form_data=None,
                form_errors=[],
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        patients_dropdown, doctors_dropdown = fetch_appointment_dropdowns(cursor)
        appointments_list = fetch_appointments(cursor, search_query, status_filter)

        return render_template(
            "appointments.html",
            appointments_list=appointments_list,
            patients_dropdown=patients_dropdown,
            doctors_dropdown=doctors_dropdown,
            search_query=search_query,
            status_filter=status_filter,
            form_data=None,
            form_errors=[],
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in appointments(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "appointments.html",
                appointments_list=[],
                patients_dropdown=[],
                doctors_dropdown=[],
                search_query=search_query,
                status_filter=status_filter,
                form_data=None,
                form_errors=[],
                db_connected=False,
                db_error="Failed to load appointment records. Please check the terminal logs.",
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/appointments/add", methods=["POST"])
def add_appointment():
    """Validate and insert a new appointment record using parameterized SQL."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to book the appointment.", "error")
        return redirect(url_for("appointments"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cleaned, errors = validate_appointment_form(request.form, cursor)

        if errors:
            patients_dropdown, doctors_dropdown = fetch_appointment_dropdowns(cursor)
            appointments_list = fetch_appointments(cursor)
            return (
                render_template(
                    "appointments.html",
                    appointments_list=appointments_list,
                    patients_dropdown=patients_dropdown,
                    doctors_dropdown=doctors_dropdown,
                    search_query="",
                    status_filter="all",
                    form_data=request.form,
                    form_errors=errors,
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            INSERT INTO appointment (patient_id, doctor_id, appointment_date, reason, status)
            VALUES (%s, %s, %s, %s, %s);
            """,
            (
                cleaned["patient_id"],
                cleaned["doctor_id"],
                cleaned["appointment_date"],
                cleaned["reason"],
                cleaned["status"],
            ),
        )
        connection.commit()
        new_id = cursor.lastrowid
        logger.info("Booked new appointment ID=%s", new_id)
        flash(
            f"Appointment #{new_id} booked successfully with status '{cleaned['status']}'.",
            "success",
        )
        return redirect(url_for("appointments"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in add_appointment(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while booking the appointment. Please check logs.", "error")
        return redirect(url_for("appointments"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/appointments/status/<int:appointment_id>", methods=["POST"])
def update_appointment_status(appointment_id):
    """Update an existing appointment status using parameterized SQL."""
    new_status = (request.form.get("status") or "").strip()
    search_query = (request.form.get("q") or "").strip()
    status_filter = (request.form.get("status_filter") or "all").strip()

    redirect_params = {}
    if search_query:
        redirect_params["q"] = search_query
    if status_filter in ALLOWED_APPOINTMENT_STATUSES:
        redirect_params["status"] = status_filter

    if new_status not in ALLOWED_APPOINTMENT_STATUSES:
        flash("Invalid appointment status selected.", "error")
        return redirect(url_for("appointments", **redirect_params))

    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to update appointment status.", "error")
        return redirect(url_for("appointments", **redirect_params))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT appointment_id FROM appointment WHERE appointment_id = %s;",
            (appointment_id,),
        )
        if cursor.fetchone() is None:
            flash(f"Appointment #{appointment_id} was not found.", "error")
            return redirect(url_for("appointments", **redirect_params))

        cursor.execute(
            "UPDATE appointment SET status = %s WHERE appointment_id = %s;",
            (new_status, appointment_id),
        )
        connection.commit()
        logger.info("Updated appointment ID=%s status=%s", appointment_id, new_status)
        flash(
            f"Appointment #{appointment_id} status updated to '{new_status}'.",
            "success",
        )
        return redirect(url_for("appointments", **redirect_params))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in update_appointment_status(%s): errno=%s sqlstate=%s msg=%s",
            appointment_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while updating appointment status. Please check logs.", "error")
        return redirect(url_for("appointments", **redirect_params))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/admissions", methods=["GET"])
def admissions():
    """Display all admissions with search, status filter, and new admission form."""
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip()
    if status_filter not in ALLOWED_ADMISSION_STATUSES:
        status_filter = "all"

    connection = get_db_connection()
    if connection is None:
        return (
            render_template(
                "admissions.html",
                admissions_list=[],
                patients_dropdown=[],
                search_query=search_query,
                status_filter=status_filter,
                form_data=None,
                form_errors=[],
                today_iso=date.today().isoformat(),
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        patients_dropdown = fetch_patients_dropdown(cursor)
        admissions_list = fetch_admissions(cursor, search_query, status_filter)

        return render_template(
            "admissions.html",
            admissions_list=admissions_list,
            patients_dropdown=patients_dropdown,
            search_query=search_query,
            status_filter=status_filter,
            form_data=None,
            form_errors=[],
            today_iso=date.today().isoformat(),
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in admissions(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "admissions.html",
                admissions_list=[],
                patients_dropdown=[],
                search_query=search_query,
                status_filter=status_filter,
                form_data=None,
                form_errors=[],
                today_iso=date.today().isoformat(),
                db_connected=False,
                db_error="Failed to load admission records. Please check the terminal logs.",
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/admissions/add", methods=["POST"])
def add_admission():
    """Validate and insert a new patient admission using parameterized SQL."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to save the admission record.", "error")
        return redirect(url_for("admissions"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cleaned, errors = validate_admission_form(request.form, cursor)

        if errors:
            patients_dropdown = fetch_patients_dropdown(cursor)
            admissions_list = fetch_admissions(cursor)
            return (
                render_template(
                    "admissions.html",
                    admissions_list=admissions_list,
                    patients_dropdown=patients_dropdown,
                    search_query="",
                    status_filter="all",
                    form_data=request.form,
                    form_errors=errors,
                    today_iso=date.today().isoformat(),
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            INSERT INTO admission (patient_id, ward, bed_number, admit_date, discharge_date, status)
            VALUES (%s, %s, %s, %s, %s, %s);
            """,
            (
                cleaned["patient_id"],
                cleaned["ward"],
                cleaned["bed_number"],
                cleaned["admit_date"],
                cleaned["discharge_date"],
                cleaned["status"],
            ),
        )
        connection.commit()
        new_id = cursor.lastrowid
        logger.info("Created new admission ID=%s status=%s", new_id, cleaned["status"])
        flash(
            f"Admission #{new_id} recorded successfully (Status: {cleaned['status']}).",
            "success",
        )
        return redirect(url_for("admissions"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in add_admission(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while recording admission. Please check logs.", "error")
        return redirect(url_for("admissions"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/admissions/update/<int:admission_id>", methods=["POST"])
def update_admission(admission_id):
    """Update admission status and discharge date with strict business rule validation."""
    new_status = (request.form.get("status") or "").strip()
    discharge_date_raw = (request.form.get("discharge_date") or "").strip()
    search_query = (request.form.get("q") or "").strip()
    status_filter = (request.form.get("status_filter") or "all").strip()

    redirect_params = {}
    if search_query:
        redirect_params["q"] = search_query
    if status_filter in ALLOWED_ADMISSION_STATUSES:
        redirect_params["status"] = status_filter

    if new_status not in ALLOWED_ADMISSION_STATUSES:
        flash("Invalid admission status selected.", "error")
        return redirect(url_for("admissions", **redirect_params))

    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to update the admission.", "error")
        return redirect(url_for("admissions", **redirect_params))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cursor.execute(
            "SELECT admission_id, admit_date FROM admission WHERE admission_id = %s;",
            (admission_id,),
        )
        existing = cursor.fetchone()
        if existing is None:
            flash(f"Admission #{admission_id} was not found.", "error")
            return redirect(url_for("admissions", **redirect_params))

        existing_admit_date = to_date_obj(existing.get("admit_date"))

        if new_status == "Admitted":
            new_discharge_date = None
        else:
            if not discharge_date_raw:
                flash(
                    f"Admission #{admission_id}: Discharge date is required when status is Discharged.",
                    "error",
                )
                return redirect(url_for("admissions", **redirect_params))

            parsed_discharge = to_date_obj(discharge_date_raw)
            if parsed_discharge is None:
                flash("Discharge date must be a valid date (YYYY-MM-DD).", "error")
                return redirect(url_for("admissions", **redirect_params))

            if existing_admit_date is not None and parsed_discharge < existing_admit_date:
                flash(
                    f"Admission #{admission_id}: Discharge date must be on or after the admission date ({existing_admit_date.isoformat()}).",
                    "error",
                )
                return redirect(url_for("admissions", **redirect_params))

            new_discharge_date = discharge_date_raw

        cursor.execute(
            """
            UPDATE admission
            SET status = %s,
                discharge_date = %s
            WHERE admission_id = %s;
            """,
            (new_status, new_discharge_date, admission_id),
        )
        connection.commit()
        logger.info(
            "Updated admission ID=%s status=%s discharge_date=%s",
            admission_id,
            new_status,
            new_discharge_date,
        )
        flash(
            f"Admission #{admission_id} updated to '{new_status}'.",
            "success",
        )
        return redirect(url_for("admissions", **redirect_params))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in update_admission(%s): errno=%s sqlstate=%s msg=%s",
            admission_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while updating the admission. Please check logs.", "error")
        return redirect(url_for("admissions", **redirect_params))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/departments", methods=["GET"])
def departments():
    """Display all departments with doctor counts, search, and edit mode."""
    search_query = request.args.get("q", "").strip()
    edit_id = request.args.get("edit", type=int)

    connection = get_db_connection()
    if connection is None:
        return (
            render_template(
                "departments.html",
                departments_list=[],
                search_query=search_query,
                edit_department=None,
                form_data=None,
                form_errors=[],
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        departments_list = fetch_departments_with_counts(cursor, search_query)

        edit_department_row = None
        if edit_id is not None:
            cursor.execute(
                """
                SELECT dept_id, dept_name, location
                FROM department
                WHERE dept_id = %s;
                """,
                (edit_id,),
            )
            edit_department_row = cursor.fetchone()
            if edit_department_row is None:
                flash(f"Department #{edit_id} was not found.", "error")

        return render_template(
            "departments.html",
            departments_list=departments_list,
            search_query=search_query,
            edit_department=edit_department_row,
            form_data=None,
            form_errors=[],
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in departments(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "departments.html",
                departments_list=[],
                search_query=search_query,
                edit_department=None,
                form_data=None,
                form_errors=[],
                db_connected=False,
                db_error="Failed to load department records. Please check the terminal logs.",
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/departments/add", methods=["POST"])
def add_department():
    """Validate and insert a new unique department record using parameterized SQL."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to save the department.", "error")
        return redirect(url_for("departments"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        cleaned, errors = validate_department_form(request.form, cursor)

        if errors:
            departments_list = fetch_departments_with_counts(cursor)
            return (
                render_template(
                    "departments.html",
                    departments_list=departments_list,
                    search_query="",
                    edit_department=None,
                    form_data=request.form,
                    form_errors=errors,
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            INSERT INTO department (dept_name, location)
            VALUES (%s, %s);
            """,
            (cleaned["dept_name"], cleaned["location"]),
        )
        connection.commit()
        new_id = cursor.lastrowid
        logger.info("Added new department ID=%s name=%s", new_id, cleaned["dept_name"])
        flash(
            f"Department '{cleaned['dept_name']}' added successfully (ID #{new_id}).",
            "success",
        )
        return redirect(url_for("departments"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in add_department(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        if err.errno == 1062:
            flash("A department with that name already exists.", "error")
        else:
            flash("Database error while adding the department. Please check logs.", "error")
        return redirect(url_for("departments"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/departments/edit/<int:dept_id>", methods=["POST"])
def edit_department(dept_id):
    """Validate and update an existing department name and location."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to update the department.", "error")
        return redirect(url_for("departments"))

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT dept_id FROM department WHERE dept_id = %s;",
            (dept_id,),
        )
        if cursor.fetchone() is None:
            flash(f"Department #{dept_id} was not found.", "error")
            return redirect(url_for("departments"))

        cleaned, errors = validate_department_form(
            request.form, cursor, exclude_dept_id=dept_id
        )

        if errors:
            departments_list = fetch_departments_with_counts(cursor)
            return (
                render_template(
                    "departments.html",
                    departments_list=departments_list,
                    search_query="",
                    edit_department={"dept_id": dept_id},
                    form_data=request.form,
                    form_errors=errors,
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            UPDATE department
            SET dept_name = %s,
                location = %s
            WHERE dept_id = %s;
            """,
            (cleaned["dept_name"], cleaned["location"], dept_id),
        )
        connection.commit()
        logger.info("Updated department ID=%s", dept_id)
        flash(
            f"Department #{dept_id} ('{cleaned['dept_name']}') updated successfully.",
            "success",
        )
        return redirect(url_for("departments"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in edit_department(%s): errno=%s sqlstate=%s msg=%s",
            dept_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        if err.errno == 1062:
            flash("A department with that name already exists.", "error")
        else:
            flash("Database error while updating the department. Please check logs.", "error")
        return redirect(url_for("departments"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/billing", methods=["GET"])
def billing():
    """Display all bills with search, status filtering, and create/edit form."""
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "all").strip()
    if status_filter not in ALLOWED_PAYMENT_STATUSES:
        status_filter = "all"
    edit_id = request.args.get("edit", type=int)

    connection = get_db_connection()
    if connection is None:
        return (
            render_template(
                "billing.html",
                bills_list=[],
                patients_dropdown=[],
                search_query=search_query,
                status_filter=status_filter,
                edit_bill=None,
                form_data=None,
                form_errors=[],
                today_iso=date.today().isoformat(),
                db_connected=False,
                db_error=(
                    "Could not connect to the MySQL database. "
                    "Please make sure MySQL is running and MYSQL_PASSWORD is set."
                ),
            ),
            500,
        )

    cursor = None
    try:
        cursor = connection.cursor(dictionary=True)
        patients_dropdown = fetch_patients_dropdown(cursor)
        bills_list = fetch_bills(cursor, search_query, status_filter)

        edit_bill_row = None
        if edit_id is not None:
            cursor.execute(
                """
                SELECT bill_id, patient_id, bill_date, consultation_fee, service_charge,
                       total_amount, amount_paid, payment_status
                FROM bill
                WHERE bill_id = %s;
                """,
                (edit_id,),
            )
            edit_bill_row = cursor.fetchone()
            if edit_bill_row is None:
                flash(f"Bill #{edit_id} was not found.", "error")
            else:
                if hasattr(edit_bill_row.get("bill_date"), "strftime"):
                    edit_bill_row["bill_date"] = edit_bill_row["bill_date"].strftime(
                        "%Y-%m-%d"
                    )
                edit_bill_row["consultation_fee"] = f"{to_decimal(edit_bill_row.get('consultation_fee')):.2f}"
                edit_bill_row["service_charge"] = f"{to_decimal(edit_bill_row.get('service_charge')):.2f}"
                edit_bill_row["amount_paid"] = f"{to_decimal(edit_bill_row.get('amount_paid')):.2f}"

        return render_template(
            "billing.html",
            bills_list=bills_list,
            patients_dropdown=patients_dropdown,
            search_query=search_query,
            status_filter=status_filter,
            edit_bill=edit_bill_row,
            form_data=None,
            form_errors=[],
            today_iso=date.today().isoformat(),
            db_connected=True,
            db_error=None,
        )
    except Error as err:
        logger.error(
            "MySQL query error in billing(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        return (
            render_template(
                "billing.html",
                bills_list=[],
                patients_dropdown=[],
                search_query=search_query,
                status_filter=status_filter,
                edit_bill=None,
                form_data=None,
                form_errors=[],
                today_iso=date.today().isoformat(),
                db_connected=False,
                db_error="Failed to load billing records. Please check the terminal logs.",
            ),
            500,
        )
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/billing/add", methods=["POST"])
def add_bill():
    """Validate and insert a new bill inside a database transaction."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to create the bill.", "error")
        return redirect(url_for("billing"))

    cursor = None
    try:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)
        cleaned, errors = validate_bill_form(request.form, cursor)

        if errors:
            connection.rollback()
            patients_dropdown = fetch_patients_dropdown(cursor)
            bills_list = fetch_bills(cursor)
            return (
                render_template(
                    "billing.html",
                    bills_list=bills_list,
                    patients_dropdown=patients_dropdown,
                    search_query="",
                    status_filter="all",
                    edit_bill=None,
                    form_data=request.form,
                    form_errors=errors,
                    today_iso=date.today().isoformat(),
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            INSERT INTO bill (
                patient_id, bill_date, consultation_fee, service_charge,
                total_amount, amount_paid, payment_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s);
            """,
            (
                cleaned["patient_id"],
                cleaned["bill_date"],
                cleaned["consultation_fee"],
                cleaned["service_charge"],
                cleaned["total_amount"],
                cleaned["amount_paid"],
                cleaned["payment_status"],
            ),
        )
        connection.commit()
        new_id = cursor.lastrowid
        logger.info(
            "Created bill ID=%s total=%s paid=%s status=%s",
            new_id,
            cleaned["total_amount"],
            cleaned["amount_paid"],
            cleaned["payment_status"],
        )
        flash(
            f"Bill #{new_id} created (Total: {cleaned['total_amount']:.2f}, Status: {cleaned['payment_status']}).",
            "success",
        )
        return redirect(url_for("billing"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in add_bill(): errno=%s sqlstate=%s msg=%s",
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while creating the bill. Please check logs.", "error")
        return redirect(url_for("billing"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/billing/edit/<int:bill_id>", methods=["POST"])
def edit_bill(bill_id):
    """Validate and update bill details inside a transaction with row locking."""
    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to update the bill.", "error")
        return redirect(url_for("billing"))

    cursor = None
    try:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            "SELECT bill_id FROM bill WHERE bill_id = %s FOR UPDATE;",
            (bill_id,),
        )
        if cursor.fetchone() is None:
            connection.rollback()
            flash(f"Bill #{bill_id} was not found.", "error")
            return redirect(url_for("billing"))

        cleaned, errors = validate_bill_form(request.form, cursor)

        if errors:
            connection.rollback()
            patients_dropdown = fetch_patients_dropdown(cursor)
            bills_list = fetch_bills(cursor)
            return (
                render_template(
                    "billing.html",
                    bills_list=bills_list,
                    patients_dropdown=patients_dropdown,
                    search_query="",
                    status_filter="all",
                    edit_bill={"bill_id": bill_id},
                    form_data=request.form,
                    form_errors=errors,
                    today_iso=date.today().isoformat(),
                    db_connected=True,
                    db_error=None,
                ),
                400,
            )

        cursor.execute(
            """
            UPDATE bill
            SET patient_id = %s,
                bill_date = %s,
                consultation_fee = %s,
                service_charge = %s,
                total_amount = %s,
                amount_paid = %s,
                payment_status = %s
            WHERE bill_id = %s;
            """,
            (
                cleaned["patient_id"],
                cleaned["bill_date"],
                cleaned["consultation_fee"],
                cleaned["service_charge"],
                cleaned["total_amount"],
                cleaned["amount_paid"],
                cleaned["payment_status"],
                bill_id,
            ),
        )
        connection.commit()
        logger.info(
            "Updated bill ID=%s total=%s paid=%s status=%s",
            bill_id,
            cleaned["total_amount"],
            cleaned["amount_paid"],
            cleaned["payment_status"],
        )
        flash(
            f"Bill #{bill_id} updated (Total: {cleaned['total_amount']:.2f}, Status: {cleaned['payment_status']}).",
            "success",
        )
        return redirect(url_for("billing"))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in edit_bill(%s): errno=%s sqlstate=%s msg=%s",
            bill_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while updating the bill. Please check logs.", "error")
        return redirect(url_for("billing"))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


@app.route("/billing/pay/<int:bill_id>", methods=["POST"])
def record_payment(bill_id):
    """Record an incremental patient payment safely using SELECT ... FOR UPDATE."""
    search_query = (request.form.get("q") or "").strip()
    status_filter = (request.form.get("status_filter") or "all").strip()

    redirect_params = {}
    if search_query:
        redirect_params["q"] = search_query
    if status_filter in ALLOWED_PAYMENT_STATUSES:
        redirect_params["status"] = status_filter

    pay_errors = []
    payment_amount = parse_money_input(
        request.form.get("payment_amount"), "Payment amount", pay_errors
    )
    if pay_errors:
        flash(f"Bill #{bill_id}: {pay_errors[0]}", "error")
        return redirect(url_for("billing", **redirect_params))

    if payment_amount <= ZERO_MONEY:
        flash(f"Bill #{bill_id}: Payment amount must be greater than zero.", "error")
        return redirect(url_for("billing", **redirect_params))

    connection = get_db_connection()
    if connection is None:
        flash("Could not connect to MySQL to record the payment.", "error")
        return redirect(url_for("billing", **redirect_params))

    cursor = None
    try:
        connection.start_transaction()
        cursor = connection.cursor(dictionary=True)

        cursor.execute(
            """
            SELECT bill_id, total_amount, amount_paid
            FROM bill
            WHERE bill_id = %s
            FOR UPDATE;
            """,
            (bill_id,),
        )
        bill_row = cursor.fetchone()
        if bill_row is None:
            connection.rollback()
            flash(f"Bill #{bill_id} was not found.", "error")
            return redirect(url_for("billing", **redirect_params))

        total_amount = to_decimal(bill_row.get("total_amount"))
        existing_paid = to_decimal(bill_row.get("amount_paid"))
        remaining_balance = (total_amount - existing_paid).quantize(
            MONEY_QUANT, rounding=ROUND_HALF_UP
        )

        if remaining_balance <= ZERO_MONEY:
            connection.rollback()
            flash(f"Bill #{bill_id} is already fully paid.", "error")
            return redirect(url_for("billing", **redirect_params))

        if payment_amount > remaining_balance:
            connection.rollback()
            flash(
                f"Bill #{bill_id}: Payment ({payment_amount:.2f}) exceeds remaining balance ({remaining_balance:.2f}).",
                "error",
            )
            return redirect(url_for("billing", **redirect_params))

        new_amount_paid = (existing_paid + payment_amount).quantize(
            MONEY_QUANT, rounding=ROUND_HALF_UP
        )
        new_status = derive_payment_status(total_amount, new_amount_paid)

        cursor.execute(
            """
            UPDATE bill
            SET amount_paid = %s,
                payment_status = %s
            WHERE bill_id = %s;
            """,
            (new_amount_paid, new_status, bill_id),
        )
        connection.commit()
        logger.info(
            "Recorded payment on bill ID=%s added=%s total_paid=%s status=%s",
            bill_id,
            payment_amount,
            new_amount_paid,
            new_status,
        )
        flash(
            f"Recorded payment of {payment_amount:.2f} for Bill #{bill_id}. Status is now '{new_status}'.",
            "success",
        )
        return redirect(url_for("billing", **redirect_params))
    except Error as err:
        connection.rollback()
        logger.error(
            "MySQL error in record_payment(%s): errno=%s sqlstate=%s msg=%s",
            bill_id,
            err.errno,
            err.sqlstate,
            err.msg,
        )
        flash("Database error while recording payment. Please check logs.", "error")
        return redirect(url_for("billing", **redirect_params))
    finally:
        if cursor is not None:
            cursor.close()
        if connection.is_connected():
            connection.close()


if __name__ == "__main__":
    app.run(debug=True)

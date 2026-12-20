import csv
import html
import json
import os
import re
import tempfile
import threading
import traceback
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory, redirect
from flask_mail import Mail, Message
from dotenv import load_dotenv
from supabase import create_client
import requests

app = Flask(__name__, static_folder=None)

load_dotenv()
load_dotenv(".env.local", override=True)
app.config["MAIL_SERVER"] = "smtp.gmail.com"
app.config["MAIL_PORT"] = 587
app.config["MAIL_USE_TLS"] = True
app.config["MAIL_USE_SSL"] = False
app.config["MAIL_USERNAME"] = os.getenv("MAIL_USERNAME")
app.config["MAIL_PASSWORD"] = os.getenv("MAIL_PASSWORD")
app.config["MAIL_DEFAULT_SENDER"] = os.getenv("MAIL_USERNAME")

mail = Mail(app)

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
SUPABASE_ENABLED = bool(SUPABASE_URL and SUPABASE_KEY)
supabase = None

PROTECTED_FILES = {
  ".env", "server.py", "requirements.txt", ".gitignore",
  "database.db", "vercel.json", "package.json", "package-lock.json",
  "README.md", "progress_report.md",
}
PROTECTED_PREFIXES = {"api", "data", "__pycache__", "node_modules"}
PROTECTED_EXTS = {".py", ".pyc", ".pyo", ".env", ".db", ".sqlite3", ".md", ".log", ".csv", ".json"}
PRIVATE_ASSET_FILES = {
  "contacts.json", "contacts.csv",
  "registrations.json", "registrations.csv",
  "goods_donations.json", "goods_donations.csv",
}
IS_SERVERLESS = bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME"))


def _esc(value):
  """Escapes user-supplied values for safe insertion into HTML emails."""
  return html.escape(str(value or ""), quote=True)


def _clean_header(value):
  """Removes CR/LF characters from email headers to prevent header injection."""
  return re.sub(r"[\r\n]+", " ", str(value or "")).strip()


def get_data_dir():
  """Returns a writable directory outside public/ for local fallback storage."""
  default_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
  try:
    os.makedirs(default_dir, exist_ok=True)
    test_file = os.path.join(default_dir, ".write_test")
    with open(test_file, "w", encoding="utf-8") as f:
      f.write("ok")
    os.remove(test_file)
    return default_dir
  except OSError:
    temp_dir = os.path.join(tempfile.gettempdir(), "zanzavat_data")
    try:
      os.makedirs(temp_dir, exist_ok=True)
    except OSError:
      pass
    return temp_dir


DATA_DIR = get_data_dir()
REGISTRATIONS_JSON = os.path.join(DATA_DIR, "registrations.json")
REGISTRATIONS_CSV = os.path.join(DATA_DIR, "registrations.csv")
CONTACTS_JSON = os.path.join(DATA_DIR, "contacts.json")
CONTACTS_CSV = os.path.join(DATA_DIR, "contacts.csv")
GOODS_DONATIONS_JSON = os.path.join(DATA_DIR, "goods_donations.json")
GOODS_DONATIONS_CSV = os.path.join(DATA_DIR, "goods_donations.csv")


def ensure_local_data_files():
  """Ensures local storage directories and JSON/CSV files exist for fallback."""
  try:
    os.makedirs(DATA_DIR, exist_ok=True)

    for path in (REGISTRATIONS_JSON, CONTACTS_JSON, GOODS_DONATIONS_JSON):
      if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
          json.dump([], f, indent=2, ensure_ascii=False)

    if not os.path.exists(REGISTRATIONS_CSV):
      with open(REGISTRATIONS_CSV, "w", newline="", encoding="utf-8") as f:
        fieldnames = ["name", "email", "phone", "interest", "message", "timestamp"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

    if not os.path.exists(CONTACTS_CSV):
      with open(CONTACTS_CSV, "w", newline="", encoding="utf-8") as f:
        fieldnames = ["name", "email", "phone", "subject", "message", "timestamp"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()

    if not os.path.exists(GOODS_DONATIONS_CSV):
      with open(GOODS_DONATIONS_CSV, "w", newline="", encoding="utf-8") as f:
        fieldnames = ["name", "email", "phone", "category", "items", "delivery_method", "address", "message", "timestamp"]
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
  except OSError as err:
    print(f"[INFO] Running in a read-only filesystem environment; skipping local fallback file creation ({err}).")


def init_supabase():
  """Initializes the Supabase client for cloud storage, with local fallback."""
  global supabase
  ensure_local_data_files()

  if not SUPABASE_ENABLED:
    print("[INFO] Supabase credentials not configured; using local fallback storage.")
    return

  try:
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    # Check connectivity to registrations table
    supabase.table("registrations").select("*").limit(1).execute()
    print("[OK] Supabase client initialized successfully.")
  except Exception as e:
    print(f"[WARNING] Supabase initialization check failed: {e}")
    print("[INFO] Falling back to local storage.")
    supabase = None


def save_local_json(filepath, record):
  """Saves a record to a local JSON file."""
  try:
    data = []
    if os.path.exists(filepath):
      with open(filepath, "r", encoding="utf-8") as f:
        try:
          data = json.load(f)
        except json.JSONDecodeError:
          data = []
    if not isinstance(data, list):
      data = []
    data.append(record)
    with open(filepath, "w", encoding="utf-8") as f:
      json.dump(data, f, indent=2, ensure_ascii=False)
  except OSError as err:
    print(f"[WARNING] Could not save local JSON fallback: {err}")
  return record


def save_local_csv(filepath, record, fieldnames):
  """Saves a record to a local CSV file."""
  try:
    write_header = (not os.path.exists(filepath)) or os.path.getsize(filepath) == 0
    with open(filepath, "a", newline="", encoding="utf-8") as f:
      writer = csv.DictWriter(f, fieldnames=fieldnames)
      if write_header:
        writer.writeheader()
      writer.writerow(record)
  except OSError as err:
    print(f"[WARNING] Could not save local CSV fallback: {err}")
  return record


def insert_registration(record):
  """Inserts a volunteer registration record into Supabase or falls back to local storage."""
  if supabase:
    try:
      response = supabase.table("registrations").insert(record).execute()
      return response.data
    except Exception as e:
      print(f"[WARNING] Supabase registration save failed; saving locally. Error: {e}")

  save_local_json(REGISTRATIONS_JSON, record)
  save_local_csv(
    REGISTRATIONS_CSV,
    record,
    ["name", "email", "phone", "interest", "message", "timestamp"],
  )
  return record


def insert_contact(record):
  """Inserts a contact submission record into Supabase or falls back to local storage."""
  if supabase:
    try:
      response = supabase.table("contacts").insert(record).execute()
      return response.data
    except Exception as e:
      print(f"[WARNING] Supabase contact save failed; saving locally. Error: {e}")

  save_local_json(CONTACTS_JSON, record)
  save_local_csv(
    CONTACTS_CSV,
    record,
    ["name", "email", "phone", "subject", "message", "timestamp"],
  )
  return record


def insert_goods_donation(record):
  """Inserts an in-kind goods donation record into Supabase or falls back to local storage."""
  if supabase:
    try:
      response = supabase.table("goods_donations").insert(record).execute()
      return response.data
    except Exception as e:
      print(f"[WARNING] Supabase goods donation save failed; saving locally. Error: {e}")

  save_local_json(GOODS_DONATIONS_JSON, record)
  save_local_csv(
    GOODS_DONATIONS_CSV,
    record,
    ["name", "email", "phone", "category", "items", "delivery_method", "address", "message", "timestamp"],
  )
  return record


def send_goods_donation_admin_email(name, email, phone, category, items, delivery_method, address, message):
  """Sends an alert email to the organization about a new goods donation query."""
  if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
    print("[INFO] Mail credentials not set; skipping admin goods donation email.")
    return

  admin_recipients = ["zanzavatsanstha@gmail.com"]
  username = app.config.get("MAIL_USERNAME")
  if username and username not in admin_recipients:
    admin_recipients.append(username)

  delivery_label = "Drop-off at Nagpur Operations Center"

  safe_name = _esc(name)
  safe_email = _esc(email)
  safe_phone = _esc(phone)
  safe_category = _esc(category)
  safe_items = _esc(items)
  safe_address = _esc(address) if address else "N/A"
  safe_message = _esc(message) if message else "No additional notes provided."

  msg = Message(
    subject=_clean_header(f"New Goods Donation Query: {category} from {name}"),
    sender=app.config["MAIL_USERNAME"],
    recipients=admin_recipients
  )

  msg.html = f"""
<!DOCTYPE html>
<html>
<body style="margin:0;padding:30px;background:#f4f4f4;font-family:Arial,sans-serif;">

<table width="650" align="center" cellpadding="0" cellspacing="0"
style="background:#ffffff;border-radius:10px;overflow:hidden;box-shadow:0 5px 15px rgba(0,0,0,.1);">

<tr>
<td style="background:#C82333;padding:25px;text-align:center;color:white;">
<h2 style="margin:0;">Zanzavat Bahuudeshiya Shaikshanik Sanstha</h2>
<p style="margin:8px 0 0;font-size:14px;">Nagpur, Maharashtra, India • In-Kind Giving Branch</p>
</td>
</tr>

<tr>
<td style="padding:30px;">
<h2 style="color:#C82333;margin-top:0;">New Goods Donation Inquiry</h2>
<p style="color:#555;font-size:15px;line-height:1.5;">A donor has submitted a query offering physical goods to Zanzavat Sanstha:</p>

<table width="100%" cellpadding="10" style="border-collapse:collapse;margin:20px 0;">
<tr style="background:#f9f9f9;border-bottom:1px solid #eee;">
<td width="32%"><b>Donor Name</b></td>
<td>{safe_name}</td>
</tr>
<tr style="border-bottom:1px solid #eee;">
<td><b>Email</b></td>
<td><a href="mailto:{safe_email}" style="color:#C82333;font-weight:600;">{safe_email}</a></td>
</tr>
<tr style="background:#f9f9f9;border-bottom:1px solid #eee;">
<td><b>Phone</b></td>
<td><a href="tel:{safe_phone}" style="color:#C82333;font-weight:600;">{safe_phone}</a></td>
</tr>
<tr style="border-bottom:1px solid #eee;">
<td><b>Category</b></td>
<td><b style="color:#222;">{safe_category}</b></td>
</tr>
<tr style="background:#f9f9f9;border-bottom:1px solid #eee;">
<td><b>Items & Details</b></td>
<td style="white-space:pre-wrap;">{safe_items}</td>
</tr>
<tr style="border-bottom:1px solid #eee;">
<td><b>Delivery Preference</b></td>
<td>{delivery_label}</td>
</tr>
<tr style="background:#f9f9f9;border-bottom:1px solid #eee;">
<td><b>Address / Area</b></td>
<td>{safe_address}</td>
</tr>
</table>

<h3 style="margin-top:25px;color:#C82333;">Donor Notes / Message</h3>
<div style="background:#fafafa;padding:16px;border-left:5px solid #C82333;line-height:1.7;color:#333;white-space:pre-wrap;">
{safe_message}
</div>

<hr style="margin:30px 0;border:0;border-top:1px solid #eee;">
<p style="font-size:13px;color:#777;">
<b>Submitted On:</b> {datetime.now().strftime("%d %B %Y • %I:%M %p")} IST
</p>
</td>
</tr>
</table>

</body>
</html>
"""
  mail.send(msg)
  print(f"[SUCCESS] Admin goods donation email sent to {admin_recipients}")


def send_goods_donation_user_email(name, email, phone, category, items, delivery_method, address, message):
  """Sends a confirmation and acknowledgment email to the donor who submitted the query."""
  if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
    print("[INFO] Mail credentials not set; skipping donor acknowledgment email.")
    return

  if not email or "@" not in email:
    return

  delivery_label = "Drop-off at Nagpur Operations Center"

  safe_name = _esc(name)
  safe_phone = _esc(phone)
  safe_category = _esc(category)
  safe_items = _esc(items)
  safe_address = _esc(address)

  msg = Message(
    subject="Thank You for Your Donation Query | Zanzavat Sanstha Nagpur",
    sender=app.config["MAIL_USERNAME"],
    recipients=[email]
  )

  address_row = f"""<tr style="background:#f9f9f9;border-bottom:1px solid #eee;">
<td><b>Address / Area:</b></td>
<td>{safe_address}</td>
</tr>""" if address else ""

  msg.html = f"""
<!DOCTYPE html>
<html>
<body style="margin:0;padding:30px;background:#f4f4f4;font-family:Arial,sans-serif;">

<table width="650" align="center" cellpadding="0" cellspacing="0"
style="background:#ffffff;border-radius:10px;overflow:hidden;box-shadow:0 5px 15px rgba(0,0,0,.1);">

<tr>
<td style="background:#C82333;padding:25px;text-align:center;color:white;">
<h2 style="margin:0;">Zanzavat Bahuudeshiya Shaikshanik Sanstha</h2>
<p style="margin:8px 0 0;font-size:14px;">Nagpur, Maharashtra, India • Serving Communities with Compassion</p>
</td>
</tr>

<tr>
<td style="padding:30px;">
<h2 style="color:#C82333;margin-top:0;">Namaste {safe_name}, thank you!</h2>
<p style="color:#444;font-size:15px;line-height:1.6;">
We have received your donation query offering <b>{safe_category}</b> to support our community drives in Nagpur. Your compassion and generosity help bring real hope (आशा) to underprivileged children, rural students, and families in need.
</p>

<div style="background:#FFF9F9;border:1px solid #FFCDD2;border-radius:8px;padding:20px;margin:22px 0;">
<h3 style="color:#C82333;margin-top:0;font-size:16px;">Summary of Your Submission</h3>
<table width="100%" cellpadding="8" style="border-collapse:collapse;font-size:14px;">
<tr style="border-bottom:1px solid #eee;">
<td width="35%"><b>Item Category:</b></td>
<td><b>{safe_category}</b></td>
</tr>
<tr style="background:#f9f9f9;border-bottom:1px solid #eee;">
<td><b>Items & Details:</b></td>
<td style="white-space:pre-wrap;">{safe_items}</td>
</tr>
<tr style="border-bottom:1px solid #eee;">
<td><b>Delivery Method:</b></td>
<td>{delivery_label}</td>
</tr>
{address_row}
</table>
</div>

<h3 style="color:#222;font-size:16px;margin-bottom:8px;">What Happens Next?</h3>
<p style="color:#555;font-size:14px;line-height:1.6;">
Our volunteer coordination team in Nagpur will review your query and connect with you at <b>{safe_phone}</b> or this email within 24 to 48 hours to coordinate and schedule your drop-off.
</p>

<div style="background:#f7f7f7;border-left:4px solid #C82333;padding:16px;margin:22px 0;font-size:13px;color:#555;line-height:1.6;">
<b>Direct Helpline & Drop-off Information:</b><br>
<b>Drop-off Location:</b> Nagpur, Maharashtra, India<br>
<b>Helpline:</b> <a href="tel:+919322552882" style="color:#C82333;font-weight:600;">+91 93225 52882</a><br>
<b>Email:</b> <a href="mailto:zanzavatsanstha@gmail.com" style="color:#C82333;font-weight:600;">zanzavatsanstha@gmail.com</a>
</div>

<p style="color:#777;font-size:13px;text-align:center;margin-top:30px;line-height:1.5;">
Zanzavat Bahuudeshiya Shaikshanik Sanstha — Registered NGO under Societies Registration Act.<br>
Thank you for standing with our community to create positive change (परिवर्तन).
</p>
</td>
</tr>
</table>

</body>
</html>
"""
  mail.send(msg)
  print(f"[SUCCESS] Donor acknowledgment email sent to {email}")


def send_contact_email(name, email, phone, subject, message):
  """Sends a notification email for new contact form submissions."""
  if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
    print("[INFO] Mail credentials not set; skipping contact notification email.")
    return

  safe_name = _esc(name)
  safe_email = _esc(email)
  safe_phone = _esc(phone)
  safe_subject = _esc(subject)
  safe_message = _esc(message)

  msg = Message(
    subject=_clean_header(f"New Contact Form - {subject}"),
    sender=app.config["MAIL_USERNAME"],
    recipients=["zanzavatsanstha@gmail.com"]
  )

  msg.html = f"""
<!DOCTYPE html>
<html>
<body style="margin:0;padding:30px;background:#f4f4f4;font-family:Arial,sans-serif;">

<table width="650" align="center" cellpadding="0" cellspacing="0"
style="background:#ffffff;border-radius:10px;overflow:hidden;box-shadow:0 5px 15px rgba(0,0,0,.1);">

<tr>
<td style="background:#B71C1C;padding:25px;text-align:center;color:white;">
<h2 style="margin:0;">Zanzavat Bahuudeshiya Shaikshanik Sanstha</h2>
<p style="margin:8px 0 0;">Nagpur, Maharashtra, India</p>
</td>
</tr>

<tr>
<td style="padding:30px;">
<h2 style="color:#B71C1C;">📩 New Contact Form Submission</h2>

<table width="100%" cellpadding="10" style="border-collapse:collapse;">
<tr style="background:#f7f7f7;">
<td><b>Name</b></td>
<td>{safe_name}</td>
</tr>
<tr>
<td><b>Email</b></td>
<td>{safe_email}</td>
</tr>
<tr style="background:#f7f7f7;">
<td><b>Phone</b></td>
<td>{safe_phone}</td>
</tr>
<tr>
<td><b>Subject</b></td>
<td>{safe_subject}</td>
</tr>
</table>

<h3 style="margin-top:30px;color:#B71C1C;">Message</h3>
<div style="background:#fafafa;padding:18px;border-left:5px solid #B71C1C;line-height:1.7;white-space:pre-wrap;">
{safe_message}
</div>

<hr style="margin:30px 0;">
<p><b>Submitted On:</b><br>{datetime.now().strftime("%d %B %Y • %I:%M %p")}</p>
<hr>
<p style="font-size:13px;color:#777;text-align:center;">
This email was automatically generated from the Zanzavat Sanstha website.
</p>

</td>
</tr>
</table>

</body>
</html>
"""
  mail.send(msg)


def send_registration_email(name, email, phone, interest, message):
  """Sends a notification email for new volunteer registrations."""
  if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
    print("[INFO] Mail credentials not set; skipping volunteer notification email.")
    return

  msg = Message(
    subject=_clean_header(f"New Volunteer Registration - {name}"),
    sender=app.config["MAIL_USERNAME"],
    recipients=["chakolevidhitam@gmail.com"]
  )

  msg.body = f"""
New Volunteer Registration

Full Name:
{name}

Email:
{email}

Phone:
{phone}

Area of Interest:
{interest}

Motivation:
{message}
"""
  mail.send(msg)


@app.route('/')
def serve_index():
  """Serves the home page for local execution."""
  return send_from_directory('.', 'index.html')


@app.route('/about')
def serve_about():
  return send_from_directory('.', 'about.html')


@app.route('/impact')
def serve_impact():
  return send_from_directory('.', 'impact.html')


@app.route('/events')
def serve_events():
  return send_from_directory('.', 'events.html')


@app.route('/join')
def serve_join():
  return send_from_directory('.', 'join.html')


@app.route('/donate')
def serve_donate():
  return send_from_directory('.', 'donate.html')


@app.route('/donate-goods')
@app.route('/donate-goods.html')
@app.route('/donate/goods')
def serve_donate_goods():
  return send_from_directory('.', 'donate-goods.html')


@app.route('/contact')
def serve_contact():
  return send_from_directory('.', 'contact.html')


@app.route('/robots.txt')
def serve_robots():
  return send_from_directory('public', 'robots.txt')


@app.route('/sitemap.xml')
def serve_sitemap():
  return send_from_directory('public', 'sitemap.xml', mimetype='application/xml')


@app.route('/llms.txt')
def serve_llms():
  return send_from_directory('public', 'llms.txt', mimetype='text/plain')


@app.route('/llms-full.txt')
def serve_llms_full():
  return send_from_directory('public', 'llms-full.txt', mimetype='text/plain')


@app.route('/programs')
def serve_programs():
  return redirect('/#programs', code=301)


@app.route('/assets/<path:filename>')
def serve_assets(filename):
  """Serves browser-facing assets from the public assets directory, blocking private data files."""
  parts = [p for p in filename.replace('\\', '/').split('/') if p]
  basename = os.path.basename(filename)
  if any(p.startswith('.') for p in parts) or basename in PRIVATE_ASSET_FILES:
    return jsonify({"error": "Access denied"}), 403
  return send_from_directory(os.path.join('public', 'assets'), filename)


@app.route('/api/register', methods=['POST', 'OPTIONS'])
def register_volunteer():
  """Handles volunteer registration form requests, saving to Supabase (or local fallback)."""
  if request.method == 'OPTIONS':
    return jsonify({"status": "ok"}), 200

  try:
    data = request.json or {}
    name = data.get('name', '').strip()
    email = data.get('email', '').strip()
    phone = data.get('phone', '').strip()
    interest = data.get('interest', '').strip()
    message = data.get('message', '').strip() or 'General Registration'

    if not all([name, email, phone, interest]):
      return jsonify({"status": "error", "message": "Name, email, phone, and area of interest are required."}), 400

    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    record = {
      "name": name,
      "email": email,
      "phone": phone,
      "interest": interest,
      "message": message,
      "timestamp": timestamp
    }

    insert_registration(record)

    try:
      send_registration_email(name, email, phone, interest, message)
    except Exception as mail_err:
      print(f"[WARNING] Volunteer registration notification email failed: {mail_err}")

    return jsonify({"status": "success", "message": "Volunteer registered successfully!"})
  except Exception as e:
    traceback.print_exc()
    return jsonify({"status": "error", "message": str(e)}), 500


@app.route('/api/contact', methods=['POST', 'OPTIONS'])
def contact_message():
  """Handles general contact form inquiries, saving to Supabase (or local fallback)."""
  if request.method == 'OPTIONS':
    return jsonify({"status": "ok"}), 200

  try:
    data = request.json or {}
    name = data.get('name', '').strip()
    email = data.get('email', '').strip()
    phone = data.get('phone', '').strip()
    subject = data.get('subject', '').strip()
    message = data.get('message', '').strip()

    if not all([name, email, phone, subject, message]):
      return jsonify({"status": "error", "message": "All fields are required."}), 400

    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    record = {
      "name": name,
      "email": email,
      "phone": phone,
      "subject": subject,
      "message": message,
      "timestamp": timestamp
    }

    insert_contact(record)

    try:
      send_contact_email(name, email, phone, subject, message)
    except Exception as mail_err:
      print(f"[WARNING] Contact form notification email failed: {mail_err}")

    return jsonify({"status": "success", "message": "Message saved successfully!"})
  except Exception as e:
    traceback.print_exc()
    return jsonify({"status": "error", "message": str(e)}), 500


def send_goods_donation_emails_async(app_obj, name, email, phone, category, items, delivery_method, address, message):
  """Sends admin alert and donor confirmation emails asynchronously in the background."""
  with app_obj.app_context():
    # 1. Send alert email to our organization ("our mail")
    try:
      print(f"[MAIL] Sending goods donation admin alert for '{name}' ({email})...")
      send_goods_donation_admin_email(name, email, phone, category, items, delivery_method, address, message)
    except Exception as mail_err:
      print(f"[WARNING] Admin notification email for goods donation failed: {mail_err}")

    # 2. Send acknowledgment/confirmation email to the donor ("the one who is putting the query")
    try:
      print(f"[MAIL] Sending donor acknowledgment email to '{email}'...")
      send_goods_donation_user_email(name, email, phone, category, items, delivery_method, address, message)
    except Exception as user_mail_err:
      print(f"[WARNING] Donor confirmation email failed: {user_mail_err}")


@app.route('/api/donate-goods', methods=['POST', 'OPTIONS'])
def donate_goods():
  """Handles in-kind goods donation queries, saving to storage and sending notification emails."""
  if request.method == 'OPTIONS':
    return jsonify({"status": "ok"}), 200

  try:
    data = request.json or {}
    name = data.get('name', '').strip()
    email = data.get('email', '').strip()
    phone = data.get('phone', '').strip()
    category = data.get('category', '').strip() or 'General Goods'
    items = data.get('items', '').strip()
    delivery_method = data.get('delivery_method', '').strip() or 'dropoff'
    address = data.get('address', '').strip()
    message = data.get('message', '').strip()

    if not name or not email or not phone or not items:
      return jsonify({
        "status": "error",
        "message": "Name, email, phone, and items description are required."
      }), 400

    timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    record = {
      "name": name,
      "email": email,
      "phone": phone,
      "category": category,
      "items": items,
      "delivery_method": delivery_method,
      "address": address,
      "message": message,
      "timestamp": timestamp
    }

    insert_goods_donation(record)

    if IS_SERVERLESS:
      # Send synchronously in serverless environments so emails complete before the function freezes
      send_goods_donation_emails_async(app, name, email, phone, category, items, delivery_method, address, message)
    else:
      # Dispatch email sending in a background thread for fast local response
      email_thread = threading.Thread(
        target=send_goods_donation_emails_async,
        args=(app, name, email, phone, category, items, delivery_method, address, message),
        daemon=True
      )
      email_thread.start()

    return jsonify({
      "status": "success",
      "message": "Thank you! Your donation query has been received. A confirmation email has been sent to your inbox."
    })
  except Exception as e:
    traceback.print_exc()
    return jsonify({"status": "error", "message": str(e)}), 500


AI_SYSTEM_PROMPT = """You are the official, helpful AI assistant for Zanzavat Bahuudeshiya Shaikshanik Sanstha, a registered NGO based in Nagpur, Maharashtra, India.

Key Organization Details:
- Name: Zanzavat Bahuudeshiya Shaikshanik Sanstha
- Mission: Uplifting children, families, and rural communities through grassroots educational support, free healthcare checkup camps, and community welfare drives.
- Core Programs:
  1. Educating India For India: Grassroots educational drives in slum and rural communities, providing school stationery kits, notebooks, and learning support.
  2. Wellness for Every Indian: Free primary health & eye checkups, distribution of essential medicines, and doctor consultations.
  3. Relief & Distribution Drives: Seasonal clothes, winter blankets, and food ration distribution.
  4. Checkmate Championship: Annual fundraising chess championship across Vidarbha promoting strategic thinking and youth engagement.
- Contact Information:
  - Location: Nagpur, Maharashtra, India
  - Phone: +91 93225 52882
  - Email: zanzavatsanstha@gmail.com
  - Instagram: @zanzavat_sanstha
- Getting Involved: Visitors can donate funds online via the Donate page (/donate), donate physical goods such as clothes, books, stationery, or dry rations via the Donate Goods page (/donate-goods, drop-off in Nagpur), register as volunteers via the Join Us page (/join), or get in touch via the Contact Us form (/contact).

Guidelines:
- Always be polite, encouraging, empathetic, and concise.
- Answer directly and accurately based on the organization's mission.
- Reply in the language used by the user (English, Hindi, Marathi, etc.)."""


PLACEHOLDER_GROQ_KEYS = {"", "gsk_your_groq_api_key_here", "your_groq_key", "your-groq-api-key"}


def _get_valid_groq_key():
  """Returns the configured Groq API key if present and not a template placeholder."""
  key = (os.getenv("GROQ_API_KEY") or "").strip()
  if not key or key in PLACEHOLDER_GROQ_KEYS:
    return None
  return key


@app.route('/api/chat', methods=['POST', 'OPTIONS'])
def ai_chat():
  """Forwards chat requests to Groq's OpenAI-compatible API with organizational context."""
  if request.method == 'OPTIONS':
    return jsonify({"status": "ok"}), 200

  data = request.get_json(silent=True) or {}
  message = str(data.get('message', '')).strip()
  raw_history = data.get('history')
  ai_url = os.getenv('GROQ_API_URL', 'https://api.groq.com/openai/v1/chat/completions').strip()
  ai_key = _get_valid_groq_key()
  model_name = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()

  if not message:
    return jsonify({"status": "error", "message": "Please enter a message."}), 400

  if not ai_key:
    return jsonify({
      "status": "error",
      "message": "GROQ_API_KEY is not configured. Add GROQ_API_KEY to your .env file (or deployment environment variables) and restart the server."
    }), 503

  messages_payload = [{"role": "system", "content": AI_SYSTEM_PROMPT}]
  if isinstance(raw_history, list):
    for item in raw_history[-8:]:
      if isinstance(item, dict):
        role = item.get("role")
        content = str(item.get("content", "")).strip()
        if role in ("user", "assistant") and content:
          messages_payload.append({"role": role, "content": content[:1500]})
  if not messages_payload or messages_payload[-1].get("role") != "user" or messages_payload[-1].get("content") != message:
    messages_payload.append({"role": "user", "content": message})

  try:
    headers = {
      "Content-Type": "application/json",
      "Authorization": f"Bearer {ai_key}"
    }

    payload = {
      "model": model_name,
      "messages": messages_payload,
      "temperature": 0.7,
      "max_completion_tokens": 1024
    }

    response = requests.post(
      ai_url,
      headers=headers,
      json=payload,
      timeout=60
    )

    if not response.ok:
      print(f"[WARNING] Groq API returned status {response.status_code}: {response.text}")
      if response.status_code in (401, 403):
        return jsonify({"status": "error", "message": "Groq API authentication failed. Please verify GROQ_API_KEY in your .env file."}), 502
      return jsonify({"status": "error", "message": f"The assistant is temporarily busy (Groq API {response.status_code}). Please try again shortly."}), 502

    result = response.json()
    reply = ""
    choices = result.get("choices")
    if choices and isinstance(choices, list) and len(choices) > 0:
      reply = (choices[0].get("message", {}).get("content") or "").strip()

    if not reply:
      reply = result.get("reply") or result.get("response") or ""

    if not reply:
      return jsonify({"status": "error", "message": "The AI returned an empty response. Please ask another question."}), 502

    return jsonify({"status": "success", "reply": reply})
  except requests.Timeout:
    return jsonify({"status": "error", "message": "AI request timed out. Please try again."}), 504
  except requests.RequestException as error:
    print(f"[WARNING] AI request failed: {error}")
    return jsonify({"status": "error", "message": "Unable to reach the Groq API right now. Please try again shortly."}), 502
  except Exception as err:
    print(f"[ERROR] Unexpected AI chat error: {err}")
    return jsonify({"status": "error", "message": "An unexpected error occurred. Please try again later."}), 500


@app.route('/<path:filename>')
def serve_static(filename):
  """Serves static files and resource directories, blocking access to sensitive config, source, and data files."""
  normalized = filename.replace('\\', '/')
  parts = [p for p in normalized.split('/') if p]
  if not parts:
    return send_from_directory('.', 'index.html')
  basename = parts[-1]
  ext = os.path.splitext(basename)[1].lower()
  if (
    any(p.startswith('.') for p in parts)
    or parts[0] in PROTECTED_PREFIXES
    or basename in PROTECTED_FILES
    or basename in PRIVATE_ASSET_FILES
    or ext in PROTECTED_EXTS
  ):
    return jsonify({"error": "Access denied"}), 403
  return send_from_directory('.', filename)


@app.after_request
def add_cache_headers(response):
  """Adds CORS headers for client requests and caching for static files."""
  response.headers['Access-Control-Allow-Origin'] = '*'
  response.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS, PUT, DELETE'
  response.headers['Access-Control-Allow-Headers'] = 'Content-Type, Authorization, X-Requested-With'

  is_local = app.debug or request.host.startswith(('127.0.0.1', 'localhost'))
  if is_local and request.path.startswith('/assets/'):
    response.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
  elif request.path.startswith('/assets/'):
    response.headers['Cache-Control'] = 'public, max-age=86400, stale-while-revalidate=3600'
  elif any(request.path.endswith(ext) for ext in ('.html', '.json')) or request.path in ('/', '/about', '/impact', '/events', '/join', '/donate', '/donate-goods', '/donate-goods.html', '/contact'):
    response.headers['Cache-Control'] = 'public, max-age=300, stale-while-revalidate=60'
  return response


# Initialize Supabase client on startup
init_supabase()

if __name__ == '__main__':
  print("=========================================================")
  print(" Zanzavat Bahuudeshiya Shaikshanik Sanstha - Backend Server")
  print(" Serving Nagpur, Maharashtra, India.")
  print(" Running locally on http://127.0.0.1:5000")
  print("=========================================================")
  app.run(debug=True, port=5000, threaded=True)

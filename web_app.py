import csv
import os
import secrets
import re
import shutil
import sqlite3
from datetime import datetime
from io import BytesIO, StringIO
from pathlib import Path

from flask import (
    Flask, render_template, request, redirect, url_for, flash,
    Response, send_file, session, g
)
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from werkzeug.security import generate_password_hash, check_password_hash

from shop_core.db import init_db, connect
from shop_core import service
from shop_core.backup import create_backup, create_daily_backup_if_needed, prune_old_backups, BACKUP_DIR
from shop_core.db import DB_PATH

ROOT = Path(__file__).resolve().parent
SECRET_FILE = ROOT / ".flask_secret"

def load_secret_key():
    """Create a persistent local secret key if one does not exist."""
    env_key = os.environ.get("SHOPFLOW_SECRET_KEY")
    if env_key:
        return env_key
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    SECRET_FILE.write_text(key, encoding="utf-8")
    try:
        os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass
    return key

app = Flask(__name__)
app.config.update(
    SECRET_KEY=load_secret_key(),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    # Set SHOPFLOW_HTTPS=1 when deployed behind HTTPS.
    SESSION_COOKIE_SECURE=os.environ.get("SHOPFLOW_HTTPS") == "1",
    SESSION_COOKIE_NAME="shopflow_session",
    PERMANENT_SESSION_LIFETIME=60 * 60 * 8,
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,
)
init_db()
# Automatic local backup on the first app start each day.
try:
    create_daily_backup_if_needed()
    prune_old_backups()
except Exception as backup_error:
    # A backup failure should be visible in the terminal but must not erase data
    # or prevent the shop app from starting.
    app.logger.exception("Automatic database backup failed: %s", backup_error)

@app.before_request
def require_login():
    g.user = None
    if session.get("user_id"):
        with connect() as con:
            g.user = con.execute(
                "SELECT id, username, role, active FROM users WHERE id = ?",
                (session["user_id"],)
            ).fetchone()
        if g.user is None or not g.user["active"]:
            session.clear()
            g.user = None

    allowed = {"login", "setup", "static"}
    if request.endpoint in allowed:
        return None

    with connect() as con:
        has_admin = con.execute("SELECT 1 FROM users WHERE role='admin' AND active=1 LIMIT 1").fetchone() is not None
    if not has_admin:
        return redirect(url_for("setup"))
    if g.user is None:
        return redirect(url_for("login", next=request.path))

    # CSRF protection for every authenticated state-changing request.
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        supplied = request.form.get("_csrf_token", "")
        if not expected or not secrets.compare_digest(expected, supplied):
            return "Invalid or expired form token. Refresh the page and try again.", 400

    endpoint = request.endpoint or ""
    role = g.user["role"]
    admin_only = {"staff", "staff_toggle", "audit", "backup_restore"}
    if role != "admin" and endpoint in admin_only:
        return "You do not have permission to access this page.", 403
    if role == "cashier":
        allowed_cashier = {
            "index", "products", "sales", "customers", "customer_detail",
            "invoice", "invoice_pdf", "reports", "reports_pdf", "monthly_report_pdf", "export_reports"
        }
        if endpoint not in allowed_cashier:
            return "Your Cashier account does not have permission for this action.", 403
        if endpoint == "products" and request.method == "POST":
            return "Cashiers cannot add or change products.", 403
    return None

@app.context_processor
def inject_user():
    return {"current_user": getattr(g, "user", None), "csrf_token": csrf_token}


def csrf_token():
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


@app.after_request
def record_audit_event(response):
    user = getattr(g, "user", None)
    endpoint = request.endpoint or ""
    if user is not None and request.method == "POST" and response.status_code < 400 and endpoint not in {"logout"}:
        try:
            with connect() as con:
                con.execute("INSERT INTO audit_logs(user_id,username,action,endpoint,details) VALUES(?,?,?,?,?)",
                            (user["id"], user["username"], "POST", endpoint, request.path[:250]))
        except Exception:
            app.logger.exception("Could not write audit event")
    return response

@app.template_filter("money")
def money(value):
    return f"Rs. {float(value or 0):,.2f}"

@app.route("/setup", methods=["GET", "POST"])
def setup():
    with connect() as con:
        has_admin = con.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
    if has_admin:
        return redirect(url_for("login"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        if username != "admin":
            flash("Admin username must be admin.", "error")
        elif len(password) < 10:
            flash("Password must be at least 10 characters.", "error")
        elif password != confirm:
            flash("Passwords do not match.", "error")
        else:
            with connect() as con:
                con.execute(
                    "INSERT INTO users (username, password_hash, role, active) VALUES (?, ?, 'admin', 1)",
                    (username, generate_password_hash(password))
                )
                user = con.execute(
                    "SELECT id, username FROM users WHERE username = ?",
                    (username,)
                ).fetchone()
            session.clear()
            session["user_id"] = user["id"]
            flash("Admin account created. You are now logged in.", "success")
            return redirect(url_for("index"))

    return render_template("auth.html", mode="setup")

@app.route("/login", methods=["GET", "POST"])
def login():
    with connect() as con:
        has_admin = con.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None
    if not has_admin:
        return redirect(url_for("setup"))

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        with connect() as con:
            user = con.execute(
                "SELECT id, username, password_hash, role, active FROM users WHERE username = ?",
                (username,)
            ).fetchone()

        if user and user["active"] and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session.permanent = True
            flash("Welcome back.", "success")
            next_url = request.args.get("next", "")
            # Only allow local relative paths to avoid open redirects.
            if next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("index"))
        flash("Incorrect username or password.", "error")

    return render_template("auth.html", mode="login")

@app.post("/backup/create")
def backup_create():
    try:
        backup_path = create_backup()
        prune_old_backups()
        flash(f"Database backup created: {backup_path.name}", "success")
    except Exception:
        app.logger.exception("Manual database backup failed")
        flash("Backup could not be created. Check the VS Code terminal for details.", "error")
    return redirect(url_for("index"))

@app.route("/staff", methods=["GET", "POST"])
def staff():
    if request.method == "POST":
        try:
            service.create_staff_user(request.form.get("username"), request.form.get("password"), request.form.get("role"))
            flash("Staff account created.", "success")
        except Exception as exc:
            flash(str(exc), "error")
        return redirect(url_for("staff"))
    return render_template("staff.html", users=service.list_staff_users())


@app.post("/staff/<int:user_id>/toggle")
def staff_toggle(user_id):
    try:
        with connect() as con:
            row = con.execute("SELECT active FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise ValueError("User not found.")
        service.set_user_active(user_id, not bool(row["active"]))
        flash("Staff account status updated.", "success")
    except Exception as exc:
        flash(str(exc), "error")
    return redirect(url_for("staff"))


@app.route("/inventory", methods=["GET", "POST"])
def inventory():
    if request.method == "POST":
        try:
            new_stock = service.adjust_stock(request.form.get("product_id"), request.form.get("quantity_change"),
                                            request.form.get("reason"), request.form.get("reference"), g.user["id"])
            flash(f"Stock updated. New stock: {new_stock}.", "success")
        except Exception as exc:
            flash(str(exc), "error")
        return redirect(url_for("inventory"))
    return render_template("inventory.html", products=service.list_products(), movements=service.stock_movement_rows())


@app.route("/audit")
def audit():
    return render_template("audit.html", rows=service.audit_rows())


@app.route("/backup/restore", methods=["GET", "POST"])
def backup_restore():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    if request.method == "POST":
        filename = request.form.get("backup_name", "")
        if not re.fullmatch(r"shop_backup_[0-9_-]+\.sqlite3", filename):
            flash("Invalid backup selection.", "error")
            return redirect(url_for("backup_restore"))
        source = (BACKUP_DIR / filename).resolve()
        if source.parent != BACKUP_DIR.resolve() or not source.is_file():
            flash("Selected backup was not found.", "error")
            return redirect(url_for("backup_restore"))
        try:
            check = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
            integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
            has_users = check.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
            check.close()
            if integrity != "ok" or not has_users:
                raise ValueError("Backup is invalid or does not contain ShopFlow accounts.")
            create_backup()
            temp_path = DB_PATH.with_suffix(".restore.tmp")
            shutil.copy2(source, temp_path)
            os.replace(temp_path, DB_PATH)
            init_db()
            flash("Backup restored. Your previous database was backed up first. Please sign in again if asked.", "success")
            session.clear()
            return redirect(url_for("login"))
        except Exception as exc:
            app.logger.exception("Backup restore failed")
            flash(f"Restore failed: {exc}", "error")
            return redirect(url_for("backup_restore"))
    backups = sorted(BACKUP_DIR.glob("shop_backup_*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
    return render_template("backup_restore.html", backups=[p.name for p in backups])


@app.post("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))

@app.route("/")
def index():
    return render_template("index.html", data=service.dashboard())

@app.route("/products", methods=["GET", "POST"])
def products():
    if request.method == "POST":
        try:
            service.add_product(request.form.get("name",""), request.form.get("sku",""),
                                request.form.get("price",0), request.form.get("cost",0),
                                request.form.get("stock",0), request.form.get("reorder_level",5), g.user["id"])
            flash("Product added successfully.", "success")
        except Exception as exc:
            flash(str(exc), "error")
        return redirect(url_for("products"))
    return render_template("products.html", products=service.list_products())

@app.post("/products/<int:product_id>/delete")
def product_delete(product_id):
    service.delete_product(product_id)
    flash("Product deleted.", "success")
    return redirect(url_for("products"))

@app.route("/customers", methods=["GET", "POST"])
def customers():
    if request.method == "POST":
        try:
            service.add_customer(request.form.get("name",""), request.form.get("phone",""))
            flash("Customer added.", "success")
        except Exception as exc:
            flash(str(exc), "error")
        return redirect(url_for("customers"))
    return render_template("customers.html", customers=service.list_customers())

@app.route("/customers/<int:customer_id>")
def customer_detail(customer_id):
    customer, sales = service.customer_profile(customer_id)
    if not customer:
        flash("Customer not found.", "error")
        return redirect(url_for("customers"))
    return render_template("customer_detail.html", customer=customer, sales=sales)

@app.post("/customers/<int:customer_id>/payment")
def customer_payment(customer_id):
    try:
        service.record_customer_payment(customer_id, request.form.get("amount", ""),
                                        request.form.get("note", ""))
        flash("Customer payment recorded and allocated to the oldest pending invoice.", "success")
    except Exception as exc:
        flash(str(exc), "error")
    return redirect(url_for("customer_detail", customer_id=customer_id))

@app.route("/suppliers", methods=["GET", "POST"])
def suppliers():
    if request.method == "POST":
        try:
            service.add_supplier(request.form.get("name", ""), request.form.get("phone", ""),
                                 request.form.get("email", ""), request.form.get("address", ""))
            flash("Supplier added successfully.", "success")
        except Exception as exc:
            flash(str(exc), "error")
        return redirect(url_for("suppliers"))
    return render_template("suppliers.html", suppliers=service.list_suppliers())


@app.route("/suppliers/<int:supplier_id>")
def supplier_detail(supplier_id):
    supplier, purchases = service.supplier_profile(supplier_id)
    if not supplier:
        flash("Supplier not found.", "error")
        return redirect(url_for("suppliers"))
    return render_template("supplier_detail.html", supplier=supplier, purchases=purchases)


@app.post("/suppliers/<int:supplier_id>/payment")
def supplier_payment(supplier_id):
    try:
        service.record_supplier_payment(supplier_id, request.form.get("amount", ""), request.form.get("note", ""))
        flash("Supplier payment recorded and allocated to the oldest pending purchase.", "success")
    except Exception as exc:
        flash(str(exc), "error")
    return redirect(url_for("supplier_detail", supplier_id=supplier_id))


@app.route("/purchases", methods=["GET", "POST"])
def purchases():
    products = service.list_products()
    suppliers_list = service.list_suppliers()
    if request.method == "POST":
        try:
            product_ids = request.form.getlist("product_id")
            quantities = request.form.getlist("quantity")
            costs = request.form.getlist("unit_cost")
            items = [{"product_id": pid, "quantity": qty, "unit_cost": cost}
                     for pid, qty, cost in zip(product_ids, quantities, costs) if pid]
            purchase_id = service.create_purchase(request.form.get("supplier_id", ""), items,
                                                  request.form.get("amount_paid") or None,
                                                  request.form.get("note", ""), g.user["id"])
            flash(f"Purchase #{purchase_id} saved. Stock increased.", "success")
            return redirect(url_for("purchase_invoice", purchase_id=purchase_id))
        except Exception as exc:
            flash(str(exc), "error")
    return render_template("purchases.html", products=products, suppliers=suppliers_list)


@app.route("/purchases/<int:purchase_id>")
def purchase_invoice(purchase_id):
    purchase, items = service.purchase_details(purchase_id)
    if not purchase:
        flash("Purchase record not found.", "error")
        return redirect(url_for("purchases"))
    return render_template("purchase_invoice.html", purchase=purchase, items=items)


@app.route("/expenses", methods=["GET", "POST"])
def expenses():
    if request.method == "POST":
        try:
            service.add_expense(request.form.get("title",""), request.form.get("amount",0), request.form.get("note",""))
            flash("Expense saved.", "success")
        except Exception as exc:
            flash(str(exc), "error")
        return redirect(url_for("expenses"))
    return render_template("expenses.html", expenses=service.list_expenses())

@app.route("/sales", methods=["GET", "POST"])
def sales():
    products = service.list_products()
    customers = service.list_customers()
    if request.method == "POST":
        try:
            product_ids = request.form.getlist("product_id")
            quantities = request.form.getlist("quantity")
            items = [{"product_id": pid, "quantity": qty} for pid, qty in zip(product_ids, quantities) if pid]
            sale_id = service.create_sale(items, request.form.get("customer_id") or None,
                                          request.form.get("amount_paid") or None, g.user["id"])
            flash(f"Sale #{sale_id} completed. Stock updated.", "success")
            return redirect(url_for("invoice", sale_id=sale_id))
        except Exception as exc:
            flash(str(exc), "error")
    return render_template("sales.html", products=products, customers=customers)

@app.route("/invoice/<int:sale_id>")
def invoice(sale_id):
    sale, items = service.sale_details(sale_id)
    if not sale:
        flash("Invoice not found.", "error")
        return redirect(url_for("sales"))
    return render_template("invoice.html", sale=sale, items=items)

@app.route("/invoice/<int:sale_id>/pdf")
def invoice_pdf(sale_id):
    sale, items = service.sale_details(sale_id)
    if not sale:
        return "Invoice not found", 404
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    pdf.setTitle(f"Invoice {sale_id}")
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(50, 800, "SHOP INVOICE")
    pdf.setFont("Helvetica", 11)
    pdf.drawString(50, 775, f"Invoice: #{sale_id}")
    pdf.drawString(50, 758, f"Date: {sale['created_at']}")
    pdf.drawString(50, 741, f"Customer: {sale['customer']}")
    y = 700
    pdf.setFont("Helvetica-Bold", 10)
    pdf.drawString(50, y, "Product")
    pdf.drawString(300, y, "Qty")
    pdf.drawString(360, y, "Unit price")
    pdf.drawString(460, y, "Amount")
    y -= 22
    pdf.setFont("Helvetica", 10)
    for item in items:
        pdf.drawString(50, y, str(item["product_name"])[:38])
        pdf.drawRightString(330, y, str(item["quantity"]))
        pdf.drawRightString(430, y, f"{item['unit_price']:.2f}")
        pdf.drawRightString(545, y, f"{item['unit_price']*item['quantity']:.2f}")
        y -= 18
    y -= 20
    pdf.setFont("Helvetica-Bold", 12)
    pdf.drawRightString(545, y, f"Total: Rs. {sale['total']:.2f}")
    y -= 20
    pdf.setFont("Helvetica", 10)
    pdf.drawRightString(545, y, f"Paid: Rs. {sale['paid_amount']:.2f}")
    y -= 18
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawRightString(545, y, f"Pending: Rs. {max(0, sale['total'] - sale['paid_amount']):.2f}")
    pdf.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name=f"invoice_{sale_id}.pdf", mimetype="application/pdf")

def _draw_pdf_header(pdf, title, subtitle):
    pdf.setTitle(title)
    pdf.setFont("Helvetica-Bold", 18)
    pdf.drawString(42, 800, "SHOPFLOW")
    pdf.setFont("Helvetica-Bold", 14)
    pdf.drawString(42, 775, title)
    pdf.setFont("Helvetica", 9)
    pdf.drawString(42, 758, subtitle)
    pdf.line(42, 746, 553, 746)


def _pdf_money(value):
    return f"Rs. {float(value or 0):,.2f}"


@app.route("/reports")
def reports():
    month_key = request.args.get("month", datetime.now().strftime("%Y-%m"))
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month_key):
        month_key = datetime.now().strftime("%Y-%m")
    monthly = service.monthly_report(month_key)
    return render_template("reports.html", rows=service.report_rows(),
                           data=service.dashboard(), monthly=monthly, month=month_key)


@app.route("/reports/pdf")
def reports_pdf():
    rows = service.report_rows()
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _draw_pdf_header(pdf, "Sales Report", f"Generated: {datetime.now().strftime('%d %b %Y, %I:%M %p')} | Latest {len(rows)} sales")
    y = 720
    pdf.setFont("Helvetica-Bold", 9)
    pdf.drawString(45, y, "Sale ID")
    pdf.drawString(115, y, "Date")
    pdf.drawRightString(420, y, "Total")
    pdf.drawRightString(545, y, "Gross Profit")
    y -= 16
    pdf.setFont("Helvetica", 8)
    for row in rows:
        if y < 55:
            pdf.showPage()
            y = 790
            pdf.setFont("Helvetica-Bold", 9)
            pdf.drawString(45, y, "Sale ID")
            pdf.drawString(115, y, "Date")
            pdf.drawRightString(420, y, "Total")
            pdf.drawRightString(545, y, "Gross Profit")
            y -= 16
            pdf.setFont("Helvetica", 8)
        pdf.drawString(45, y, f"#{row['id']}")
        pdf.drawString(115, y, str(row['created_at'])[:19])
        pdf.drawRightString(420, y, _pdf_money(row['total']))
        pdf.drawRightString(545, y, _pdf_money(row['profit']))
        y -= 14
    pdf.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name="shopflow_sales_report.pdf", mimetype="application/pdf")


@app.route("/reports/monthly/pdf")
def monthly_report_pdf():
    month_key = request.args.get("month", datetime.now().strftime("%Y-%m"))
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month_key):
        month_key = datetime.now().strftime("%Y-%m")
    report = service.monthly_report(month_key)
    month_label = datetime.strptime(month_key, "%Y-%m").strftime("%B %Y")
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=A4)
    _draw_pdf_header(pdf, "Monthly Profit Report", f"Reporting period: {month_label}")
    y = 715
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(45, y, "Financial Summary")
    y -= 24
    pdf.setFont("Helvetica", 10)
    summary = [
        ("Number of sales", str(report["sales_count"])),
        ("Total sales", _pdf_money(report["sales_total"])),
        ("Gross profit", _pdf_money(report["gross_profit"])),
        ("Total expenses", _pdf_money(report["expenses"])),
        ("Net profit after recorded expenses", _pdf_money(report["net_profit"])),
    ]
    for label, value in summary:
        pdf.drawString(50, y, label)
        pdf.drawRightString(545, y, value)
        y -= 19
    y -= 12
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawString(45, y, "Sales Transactions")
    y -= 20
    pdf.setFont("Helvetica-Bold", 8)
    pdf.drawString(45, y, "Sale ID")
    pdf.drawString(115, y, "Date")
    pdf.drawRightString(420, y, "Total")
    pdf.drawRightString(545, y, "Gross Profit")
    y -= 15
    pdf.setFont("Helvetica", 8)
    for row in report["rows"]:
        if y < 65:
            pdf.showPage(); y = 790; pdf.setFont("Helvetica", 8)
        pdf.drawString(45, y, f"#{row['id']}")
        pdf.drawString(115, y, str(row['created_at'])[:19])
        pdf.drawRightString(420, y, _pdf_money(row['total']))
        pdf.drawRightString(545, y, _pdf_money(row['profit']))
        y -= 14
    if not report["rows"]:
        pdf.drawString(50, y, "No sales recorded for this month.")
        y -= 20
    if report["expense_rows"]:
        if y < 100:
            pdf.showPage(); y = 790
        y -= 10
        pdf.setFont("Helvetica-Bold", 11)
        pdf.drawString(45, y, "Recorded Expenses")
        y -= 18
        pdf.setFont("Helvetica", 8)
        for item in report["expense_rows"]:
            if y < 55:
                pdf.showPage(); y = 790; pdf.setFont("Helvetica", 8)
            pdf.drawString(45, y, str(item["title"])[:45])
            pdf.drawString(300, y, str(item["created_at"])[:10])
            pdf.drawRightString(545, y, _pdf_money(item["amount"]))
            y -= 14
    pdf.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True,
                     download_name=f"shopflow_monthly_profit_{month_key}.pdf",
                     mimetype="application/pdf")


@app.route("/reports/export")
def export_reports():
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["Sale ID", "Total (PKR)", "Profit (PKR)", "Date"])
    for row in service.report_rows():
        writer.writerow([row["id"], row["total"], row["profit"], row["created_at"]])
    return Response("\ufeff" + output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":"attachment; filename=sales_report.csv"})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)

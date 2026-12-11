from datetime import datetime
from .db import connect


def dashboard():
    """Return existing dashboard figures plus all-time analytics."""
    with connect() as con:
        products = con.execute("SELECT COUNT(*) n FROM products").fetchone()["n"]
        stock = con.execute("SELECT COALESCE(SUM(stock),0) n FROM products").fetchone()["n"]
        sales = con.execute(
            "SELECT COALESCE(SUM(total),0) n FROM sales WHERE date(created_at)=date('now','localtime')"
        ).fetchone()["n"]
        profit = con.execute(
            "SELECT COALESCE(SUM(profit),0) n FROM sales WHERE date(created_at)=date('now','localtime')"
        ).fetchone()["n"]
        expenses = con.execute(
            "SELECT COALESCE(SUM(amount),0) n FROM expenses WHERE date(created_at)=date('now','localtime')"
        ).fetchone()["n"]

        recent = con.execute("""
            SELECT s.id,s.total,s.profit,s.created_at,
                   COALESCE(c.name,'Walk-in customer') customer
            FROM sales s LEFT JOIN customers c ON c.id=s.customer_id
            ORDER BY s.id DESC LIMIT 8
        """).fetchall()

        total_sales = con.execute(
            "SELECT COALESCE(SUM(total),0) n FROM sales"
        ).fetchone()["n"]
        total_profit = con.execute(
            "SELECT COALESCE(SUM(profit),0) n FROM sales"
        ).fetchone()["n"]
        total_expenses = con.execute(
            "SELECT COALESCE(SUM(amount),0) n FROM expenses"
        ).fetchone()["n"]

        low_stock = con.execute("""
            SELECT id, name, sku, stock
            FROM products
            WHERE stock < reorder_level
            ORDER BY stock ASC, name ASC
            LIMIT 20
        """).fetchall()

        # Build a continuous six-month series, including months with zero sales.
        now = datetime.now()
        month_keys = []
        year, month = now.year, now.month
        for _ in range(5):
            month -= 1
            if month == 0:
                month = 12
                year -= 1
        start_year, start_month = year, month
        for _ in range(6):
            month_keys.append(f"{year:04d}-{month:02d}")
            month += 1
            if month == 13:
                month = 1
                year += 1

        monthly_rows = con.execute("""
            SELECT strftime('%Y-%m', created_at, 'localtime') AS month_key,
                   COALESCE(SUM(total), 0) AS amount
            FROM sales
            WHERE date(created_at, 'localtime') >= date(?, '-0 day')
            GROUP BY month_key
        """, (f"{start_year:04d}-{start_month:02d}-01",)).fetchall()
        monthly_lookup = {row["month_key"]: float(row["amount"] or 0) for row in monthly_rows}
        monthly_sales = []
        for key in month_keys:
            label = datetime.strptime(key, "%Y-%m").strftime("%b %Y")
            monthly_sales.append({"key": key, "label": label, "amount": monthly_lookup.get(key, 0.0)})
        chart_max = max((item["amount"] for item in monthly_sales), default=0)
        for item in monthly_sales:
            item["bar_width"] = (item["amount"] / chart_max * 100) if chart_max else 0

        return {
            "products": products,
            "stock": stock,
            "sales": sales,
            "profit": profit,
            "expenses": expenses,
            "recent": recent,
            "total_sales": total_sales,
            "total_profit": total_profit,
            "total_expenses": total_expenses,
            "low_stock": low_stock,
            "monthly_sales": monthly_sales,
        }


def list_products():
    with connect() as con:
        return con.execute("SELECT * FROM products ORDER BY id DESC").fetchall()


def add_product(name, sku, price, cost, stock, reorder_level=5, user_id=None):
    name = name.strip()
    if not name:
        raise ValueError("Product name is required.")
    price, cost, stock, reorder_level = float(price), float(cost), int(stock), int(reorder_level)
    if price < 0 or cost < 0 or stock < 0 or reorder_level < 0:
        raise ValueError("Price, cost, stock and reorder level cannot be negative.")
    with connect() as con:
        cur = con.execute(
            "INSERT INTO products(name,sku,price,cost,stock,reorder_level) VALUES(?,?,?,?,?,?)",
            (name, sku.strip() or None, price, cost, stock, reorder_level),
        )
        if stock:
            con.execute("INSERT INTO stock_movements(product_id,product_name,quantity_change,reason,user_id) VALUES(?,?,?,?,?)",
                        (cur.lastrowid, name, stock, "Opening stock", user_id))


def delete_product(product_id):
    with connect() as con:
        con.execute("DELETE FROM products WHERE id=?", (int(product_id),))


def list_customers():
    with connect() as con:
        return con.execute("""
            SELECT c.*, COALESCE(SUM(s.total), 0) AS total_purchases,
                   COALESCE(SUM(s.paid_amount), 0) AS total_paid,
                   COALESCE(SUM(s.total - s.paid_amount), 0) AS pending_balance
            FROM customers c LEFT JOIN sales s ON s.customer_id = c.id
            GROUP BY c.id ORDER BY c.id DESC
        """).fetchall()


def customer_profile(customer_id):
    with connect() as con:
        customer = con.execute("""
            SELECT c.*, COALESCE(SUM(s.total), 0) AS total_purchases,
                   COALESCE(SUM(s.paid_amount), 0) AS total_paid,
                   COALESCE(SUM(s.total - s.paid_amount), 0) AS pending_balance
            FROM customers c LEFT JOIN sales s ON s.customer_id = c.id
            WHERE c.id = ? GROUP BY c.id
        """, (int(customer_id),)).fetchone()
        if not customer:
            return None, []
        sales = con.execute("""
            SELECT s.id, s.total, s.profit, s.paid_amount,
                   (s.total - s.paid_amount) AS due, s.created_at
            FROM sales s WHERE s.customer_id = ? ORDER BY s.id DESC
        """, (int(customer_id),)).fetchall()
        return customer, sales


def record_customer_payment(customer_id, amount, note=""):
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise ValueError("Enter a valid payment amount.")
    if amount <= 0:
        raise ValueError("Payment must be greater than zero.")
    with connect() as con:
        customer = con.execute("SELECT id FROM customers WHERE id=?", (int(customer_id),)).fetchone()
        if not customer:
            raise ValueError("Customer not found.")
        outstanding = con.execute(
            "SELECT COALESCE(SUM(total-paid_amount),0) AS due FROM sales WHERE customer_id=?",
            (int(customer_id),)
        ).fetchone()["due"]
        if amount > float(outstanding) + 0.005:
            raise ValueError(f"Payment exceeds pending balance of Rs. {float(outstanding):,.2f}.")
        remaining = amount
        # Apply the receipt to the oldest outstanding invoices first.
        due_sales = con.execute("""
            SELECT id, total, paid_amount FROM sales
            WHERE customer_id=? AND total > paid_amount
            ORDER BY id ASC
        """, (int(customer_id),)).fetchall()
        for sale in due_sales:
            if remaining <= 0.004:
                break
            due = round(float(sale["total"]) - float(sale["paid_amount"]), 2)
            applied = min(remaining, due)
            con.execute("UPDATE sales SET paid_amount=paid_amount+? WHERE id=?", (applied, sale["id"]))
            con.execute(
                "INSERT INTO customer_payments(customer_id,sale_id,amount,note) VALUES(?,?,?,?)",
                (int(customer_id), sale["id"], applied, note.strip())
            )
            remaining = round(remaining - applied, 2)
    return amount


def add_customer(name, phone):
    if not name.strip():
        raise ValueError("Customer name is required.")
    with connect() as con:
        con.execute(
            "INSERT INTO customers(name,phone) VALUES(?,?)",
            (name.strip(), phone.strip()),
        )


def add_expense(title, amount, note=""):
    amount = float(amount)
    if not title.strip() or amount <= 0:
        raise ValueError("Enter an expense title and an amount greater than zero.")
    with connect() as con:
        con.execute(
            "INSERT INTO expenses(title,amount,note) VALUES(?,?,?)",
            (title.strip(), amount, note.strip()),
        )


def list_expenses():
    with connect() as con:
        return con.execute("SELECT * FROM expenses ORDER BY id DESC LIMIT 100").fetchall()


def create_sale(items, customer_id=None, amount_paid=None, user_id=None):
    if not items:
        raise ValueError("Add at least one item to the sale.")
    with connect() as con:
        total = profit = 0.0
        checked = []
        for item in items:
            product_id, qty = int(item["product_id"]), int(item["quantity"])
            if qty <= 0:
                raise ValueError("Quantity must be at least 1.")
            product = con.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            if not product:
                raise ValueError("A selected product no longer exists.")
            if product["stock"] < qty:
                raise ValueError(f"Not enough stock for {product['name']}. Available: {product['stock']}")
            line_total = product["price"] * qty
            line_profit = (product["price"] - product["cost"]) * qty
            total += line_total
            profit += line_profit
            checked.append((product, qty))
        if customer_id in ("", None):
            customer_id = None
        else:
            customer_id = int(customer_id)
            if not con.execute("SELECT id FROM customers WHERE id=?", (customer_id,)).fetchone():
                raise ValueError("Selected customer does not exist.")
        if amount_paid in (None, ""):
            paid = total
        else:
            try:
                paid = round(float(amount_paid), 2)
            except (TypeError, ValueError):
                raise ValueError("Enter a valid amount received.")
        if paid < 0 or paid > total + 0.005:
            raise ValueError("Amount received must be between zero and the sale total.")
        if customer_id is None and paid < total - 0.005:
            raise ValueError("Select a saved customer to record a pending balance.")
        cur = con.execute(
            "INSERT INTO sales(customer_id,total,profit,paid_amount) VALUES(?,?,?,?)",
            (customer_id, total, profit, paid),
        )
        sale_id = cur.lastrowid
        if paid > 0 and customer_id is not None:
            con.execute(
                "INSERT INTO customer_payments(customer_id,sale_id,amount,note) VALUES(?,?,?,?)",
                (customer_id, sale_id, paid, "Payment received at checkout"),
            )
        for product, qty in checked:
            con.execute(
                """INSERT INTO sale_items(sale_id,product_id,product_name,quantity,unit_price,unit_cost)
                   VALUES(?,?,?,?,?,?)""",
                (sale_id, product["id"], product["name"], qty, product["price"], product["cost"]),
            )
            con.execute("UPDATE products SET stock=stock-? WHERE id=?", (qty, product["id"]))
            con.execute("INSERT INTO stock_movements(product_id,product_name,quantity_change,reason,reference,user_id) VALUES(?,?,?,?,?,?)",
                        (product["id"], product["name"], -qty, "Sale", f"Sale #{sale_id}", user_id))
        return sale_id


def sale_details(sale_id):
    with connect() as con:
        sale = con.execute(
            """SELECT s.*,COALESCE(c.name,'Walk-in customer') customer
               FROM sales s LEFT JOIN customers c ON c.id=s.customer_id WHERE s.id=?""",
            (int(sale_id),),
        ).fetchone()
        items = con.execute("SELECT * FROM sale_items WHERE sale_id=?", (int(sale_id),)).fetchall()
        return sale, items


def report_rows():
    with connect() as con:
        return con.execute(
            "SELECT id, total, profit, created_at FROM sales ORDER BY id DESC LIMIT 500"
        ).fetchall()



def monthly_report(month_key):
    """Return sales, expenses and profit figures for YYYY-MM without changing data."""
    with connect() as con:
        sales = con.execute("""
            SELECT COUNT(*) AS count, COALESCE(SUM(total),0) AS total,
                   COALESCE(SUM(profit),0) AS gross_profit
            FROM sales WHERE strftime('%Y-%m', created_at, 'localtime') = ?
        """, (month_key,)).fetchone()
        expenses = con.execute("""
            SELECT COUNT(*) AS count, COALESCE(SUM(amount),0) AS total
            FROM expenses WHERE strftime('%Y-%m', created_at, 'localtime') = ?
        """, (month_key,)).fetchone()
        rows = con.execute("""
            SELECT id, total, profit, created_at FROM sales
            WHERE strftime('%Y-%m', created_at, 'localtime') = ?
            ORDER BY id DESC
        """, (month_key,)).fetchall()
        expense_rows = con.execute("""
            SELECT title, amount, note, created_at FROM expenses
            WHERE strftime('%Y-%m', created_at, 'localtime') = ?
            ORDER BY id DESC
        """, (month_key,)).fetchall()
        return {
            "month": month_key,
            "sales_count": sales["count"],
            "sales_total": float(sales["total"] or 0),
            "gross_profit": float(sales["gross_profit"] or 0),
            "expense_count": expenses["count"],
            "expenses": float(expenses["total"] or 0),
            "net_profit": float(sales["gross_profit"] or 0) - float(expenses["total"] or 0),
            "rows": rows,
            "expense_rows": expense_rows,
        }


def list_suppliers():
    with connect() as con:
        return con.execute("""
            SELECT sp.*, COALESCE(SUM(p.total),0) AS total_purchases,
                   COALESCE(SUM(p.paid_amount),0) AS total_paid,
                   COALESCE(SUM(p.total-p.paid_amount),0) AS pending_balance
            FROM suppliers sp LEFT JOIN purchases p ON p.supplier_id=sp.id
            GROUP BY sp.id ORDER BY sp.id DESC
        """).fetchall()


def add_supplier(name, phone="", email="", address=""):
    name = (name or "").strip()
    if not name:
        raise ValueError("Supplier name is required.")
    with connect() as con:
        con.execute("INSERT INTO suppliers(name,phone,email,address) VALUES(?,?,?,?)",
                    (name, (phone or "").strip(), (email or "").strip(), (address or "").strip()))


def supplier_profile(supplier_id):
    with connect() as con:
        supplier = con.execute("""
            SELECT sp.*, COALESCE(SUM(p.total),0) AS total_purchases,
                   COALESCE(SUM(p.paid_amount),0) AS total_paid,
                   COALESCE(SUM(p.total-p.paid_amount),0) AS pending_balance
            FROM suppliers sp LEFT JOIN purchases p ON p.supplier_id=sp.id
            WHERE sp.id=? GROUP BY sp.id
        """, (int(supplier_id),)).fetchone()
        if not supplier:
            return None, []
        purchases = con.execute("""
            SELECT id,total,paid_amount,total-paid_amount AS due,created_at,note
            FROM purchases WHERE supplier_id=? ORDER BY id DESC
        """, (int(supplier_id),)).fetchall()
        return supplier, purchases


def create_purchase(supplier_id, items, amount_paid=None, note="", user_id=None):
    if not items:
        raise ValueError("Add at least one product to the purchase.")
    with connect() as con:
        supplier = con.execute("SELECT id FROM suppliers WHERE id=?", (int(supplier_id),)).fetchone()
        if not supplier:
            raise ValueError("Select a valid supplier.")
        total = 0.0
        checked = []
        for item in items:
            product_id, qty = int(item["product_id"]), int(item["quantity"])
            unit_cost = round(float(item["unit_cost"]), 2)
            if qty <= 0 or unit_cost < 0:
                raise ValueError("Quantity must be positive and cost cannot be negative.")
            product = con.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            if not product:
                raise ValueError("A selected product no longer exists.")
            total += qty * unit_cost
            checked.append((product, qty, unit_cost))
        total = round(total, 2)
        if amount_paid in (None, ""):
            paid = total
        else:
            try:
                paid = round(float(amount_paid), 2)
            except (TypeError, ValueError):
                raise ValueError("Enter a valid amount paid.")
        if paid < 0 or paid > total + 0.005:
            raise ValueError("Amount paid must be between zero and the purchase total.")
        cur = con.execute("INSERT INTO purchases(supplier_id,total,paid_amount,note) VALUES(?,?,?,?)",
                          (int(supplier_id), total, paid, (note or "").strip()))
        purchase_id = cur.lastrowid
        if paid > 0:
            con.execute("INSERT INTO supplier_payments(supplier_id,purchase_id,amount,note) VALUES(?,?,?,?)",
                        (int(supplier_id), purchase_id, paid, "Payment at purchase"))
        for product, qty, unit_cost in checked:
            con.execute("INSERT INTO purchase_items(purchase_id,product_id,product_name,quantity,unit_cost) VALUES(?,?,?,?,?)",
                        (purchase_id, product["id"], product["name"], qty, unit_cost))
            # Increase stock and update the product's current recorded cost.
            con.execute("UPDATE products SET stock=stock+?, cost=? WHERE id=?", (qty, unit_cost, product["id"]))
            con.execute("INSERT INTO stock_movements(product_id,product_name,quantity_change,reason,reference,user_id) VALUES(?,?,?,?,?,?)",
                        (product["id"], product["name"], qty, "Supplier purchase", f"Purchase #{purchase_id}", user_id))
        return purchase_id


def record_supplier_payment(supplier_id, amount, note=""):
    try:
        amount = round(float(amount), 2)
    except (TypeError, ValueError):
        raise ValueError("Enter a valid payment amount.")
    if amount <= 0:
        raise ValueError("Payment must be greater than zero.")
    with connect() as con:
        supplier = con.execute("SELECT id FROM suppliers WHERE id=?", (int(supplier_id),)).fetchone()
        if not supplier:
            raise ValueError("Supplier not found.")
        outstanding = float(con.execute("SELECT COALESCE(SUM(total-paid_amount),0) due FROM purchases WHERE supplier_id=?",
                                         (int(supplier_id),)).fetchone()["due"])
        if amount > outstanding + 0.005:
            raise ValueError(f"Payment exceeds pending balance of Rs. {outstanding:,.2f}.")
        remaining = amount
        rows = con.execute("SELECT id,total,paid_amount FROM purchases WHERE supplier_id=? AND total>paid_amount ORDER BY id ASC",
                            (int(supplier_id),)).fetchall()
        for purchase in rows:
            if remaining <= 0.004:
                break
            due = round(float(purchase["total"])-float(purchase["paid_amount"]), 2)
            applied = min(remaining, due)
            con.execute("UPDATE purchases SET paid_amount=paid_amount+? WHERE id=?", (applied, purchase["id"]))
            con.execute("INSERT INTO supplier_payments(supplier_id,purchase_id,amount,note) VALUES(?,?,?,?)",
                        (int(supplier_id), purchase["id"], applied, (note or "").strip()))
            remaining = round(remaining-applied, 2)
    return amount


def purchase_details(purchase_id):
    with connect() as con:
        purchase = con.execute("""SELECT p.*,sp.name supplier_name,sp.phone supplier_phone
                                  FROM purchases p JOIN suppliers sp ON sp.id=p.supplier_id WHERE p.id=?""",
                               (int(purchase_id),)).fetchone()
        items = con.execute("SELECT * FROM purchase_items WHERE purchase_id=?", (int(purchase_id),)).fetchall()
        return purchase, items


def adjust_stock(product_id, quantity_change, reason, reference="", user_id=None):
    """Record a controlled stock correction and keep an immutable movement row."""
    try:
        product_id = int(product_id)
        quantity_change = int(quantity_change)
    except (TypeError, ValueError):
        raise ValueError("Select a product and enter a whole-number stock change.")
    reason = (reason or "").strip()
    if quantity_change == 0:
        raise ValueError("Stock change cannot be zero.")
    if not reason:
        raise ValueError("A reason is required for every stock adjustment.")
    with connect() as con:
        product = con.execute("SELECT id,name,stock FROM products WHERE id=?", (product_id,)).fetchone()
        if not product:
            raise ValueError("Product not found.")
        new_stock = int(product["stock"]) + quantity_change
        if new_stock < 0:
            raise ValueError(f"Stock cannot become negative. Current stock: {product['stock']}.")
        con.execute("UPDATE products SET stock=? WHERE id=?", (new_stock, product_id))
        con.execute("""INSERT INTO stock_movements
            (product_id,product_name,quantity_change,reason,reference,user_id)
            VALUES(?,?,?,?,?,?)""", (product_id, product["name"], quantity_change, reason,
                                       (reference or "").strip(), user_id))
    return new_stock


def stock_movement_rows(limit=250):
    with connect() as con:
        return con.execute("""SELECT sm.*,u.username FROM stock_movements sm
            LEFT JOIN users u ON u.id=sm.user_id ORDER BY sm.id DESC LIMIT ?""",
            (int(limit),)).fetchall()


def create_staff_user(username, password, role):
    from werkzeug.security import generate_password_hash
    username = (username or "").strip().lower()
    if not username or len(username) < 3 or len(username) > 40 or not username.replace("_", "").isalnum():
        raise ValueError("Username must be 3-40 letters, numbers or underscores.")
    if len(password or "") < 10:
        raise ValueError("Password must be at least 10 characters.")
    if role not in ("manager", "cashier"):
        raise ValueError("Choose Manager or Cashier role.")
    with connect() as con:
        con.execute("INSERT INTO users(username,password_hash,role,active) VALUES(?,?,?,1)",
                    (username, generate_password_hash(password), role))


def list_staff_users():
    with connect() as con:
        return con.execute("SELECT id,username,role,active,created_at FROM users ORDER BY id").fetchall()


def set_user_active(user_id, active):
    with connect() as con:
        row = con.execute("SELECT username,role FROM users WHERE id=?", (int(user_id),)).fetchone()
        if not row:
            raise ValueError("User not found.")
        if row["role"] == "admin":
            raise ValueError("The primary admin account cannot be disabled here.")
        con.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, int(user_id)))


def audit_rows(limit=300):
    with connect() as con:
        return con.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()

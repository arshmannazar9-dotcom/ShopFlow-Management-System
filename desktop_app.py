import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from shop_core.db import init_db, connect
from werkzeug.security import check_password_hash
from shop_core import service

BG = "#0b1020"
PANEL = "#121a2d"
TEXT = "#edf3ff"
BLUE = "#4d8dff"
MUTED = "#91a0ba"

class ShopDesktop:
    def __init__(self, root):
        self.root = root
        root.title("ShopFlow | Shop Management")
        root.geometry("1100x720")
        root.minsize(850, 580)
        root.configure(bg=BG)
        self.style = ttk.Style()
        self.style.theme_use("clam")
        self.style.configure("Treeview", background=PANEL, foreground=TEXT, fieldbackground=PANEL, rowheight=30)
        self.style.configure("Treeview.Heading", background="#20304b", foreground=TEXT, font=("Segoe UI", 10, "bold"))
        self.style.map("Treeview", background=[("selected", "#294b7c")])
        if not self.authenticate():
            root.destroy()
            return
        self.build()
        self.refresh()

    def authenticate(self):
        with connect() as con:
            has_users = con.execute("SELECT 1 FROM users WHERE active=1 LIMIT 1").fetchone()
        if not has_users:
            messagebox.showerror("ShopFlow setup required", "Create the admin account in the ShopFlow web app first, then open the desktop app.", parent=self.root)
            return False
        for _ in range(5):
            username = simpledialog.askstring("ShopFlow sign in", "Username", parent=self.root)
            if username is None:
                return False
            password = simpledialog.askstring("ShopFlow sign in", "Password", show="*", parent=self.root)
            if password is None:
                return False
            with connect() as con:
                user = con.execute("SELECT id,username,password_hash,role,active FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
            if user and user["active"] and check_password_hash(user["password_hash"], password):
                self.user = user
                self.role = user["role"]
                return True
            messagebox.showerror("Sign in failed", "Username or password is incorrect, or the account is disabled.", parent=self.root)
        return False

    def build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=22, pady=(20, 12))
        tk.Label(header, text="SHOPFLOW", bg=BG, fg=TEXT, font=("Segoe UI", 22, "bold")).pack(side="left")
        tk.Label(header, text="DESKTOP MANAGEMENT", bg=BG, fg="#52d5e8", font=("Segoe UI", 9, "bold")).pack(side="left", padx=15, pady=9)
        nav = tk.Frame(self.root, bg=BG)
        nav.pack(fill="x", padx=22, pady=8)
        actions = [("Dashboard", self.refresh), ("Products", self.products), ("New Sale", self.sale), ("Customers", self.customers),
                   ("Suppliers", self.suppliers), ("Purchases", self.purchases), ("Expenses", self.expenses), ("Reports", self.reports)]
        if self.role == "cashier":
            actions = [item for item in actions if item[0] in {"Dashboard", "Products", "New Sale", "Customers", "Reports"}]
        for label, command in actions:
            tk.Button(nav, text=label, command=command, bg="#20304b", fg=TEXT, activebackground=BLUE, activeforeground="white",
                      relief="flat", padx=14, pady=9, cursor="hand2").pack(side="left", padx=(0, 7))
        self.content = tk.Frame(self.root, bg=BG)
        self.content.pack(fill="both", expand=True, padx=22, pady=12)

    def clear(self):
        for child in self.content.winfo_children():
            child.destroy()

    def title(self, text):
        tk.Label(self.content, text=text, bg=BG, fg=TEXT, font=("Segoe UI", 19, "bold")).pack(anchor="w", pady=(0, 15))

    def button(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg=BLUE, fg="#071326", relief="flat",
                         padx=12, pady=7, font=("Segoe UI", 9, "bold"), cursor="hand2")

    def tree(self, columns, headings):
        wrap = tk.Frame(self.content, bg=BG)
        wrap.pack(fill="both", expand=True, pady=12)
        tree = ttk.Treeview(wrap, columns=columns, show="headings")
        for col, heading in zip(columns, headings):
            tree.heading(col, text=heading)
            tree.column(col, width=150, anchor="w")
        scroll = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return tree

    def refresh(self):
        self.clear()
        self.title("Business dashboard")
        data = service.dashboard()
        cards = [("Products", data["products"]), ("Items in stock", data["stock"]),
                 ("Today's sales", f"Rs. {data['sales']:,.2f}"),
                 ("Today's gross profit", f"Rs. {data['profit']:,.2f}"),
                 ("Today's expenses", f"Rs. {data['expenses']:,.2f}")]
        grid = tk.Frame(self.content, bg=BG)
        grid.pack(fill="x")
        for i, (label, value) in enumerate(cards):
            card = tk.Frame(grid, bg=PANEL, padx=18, pady=16)
            card.grid(row=i//3, column=i%3, sticky="nsew", padx=5, pady=5)
            tk.Label(card, text=label, bg=PANEL, fg=MUTED, font=("Segoe UI", 9)).pack(anchor="w")
            tk.Label(card, text=str(value), bg=PANEL, fg=TEXT, font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(7,0))
            grid.columnconfigure(i%3, weight=1)
        tk.Label(self.content, text="Recent sales", bg=BG, fg=TEXT, font=("Segoe UI", 13, "bold")).pack(anchor="w", pady=(22,8))
        tree = self.tree(("id","customer","total","date"), ("Sale","Customer","Total","Date"))
        for row in data["recent"]:
            tree.insert("", "end", values=(row["id"], row["customer"], f"Rs. {row['total']:,.2f}", row["created_at"]))

    def products(self):
        self.clear(); self.title("Products & inventory")
        form = tk.Frame(self.content, bg=PANEL, padx=12, pady=12); form.pack(fill="x")
        entries = {}
        for i, (key, label) in enumerate([("name","Product name"),("sku","SKU"),("price","Selling price"),("cost","Cost price"),("stock","Stock")]):
            box = tk.Frame(form, bg=PANEL); box.grid(row=i//3, column=i%3, sticky="ew", padx=7, pady=6)
            tk.Label(box, text=label, bg=PANEL, fg=MUTED).pack(anchor="w")
            ent = tk.Entry(box, bg="#0d1526", fg=TEXT, insertbackground=TEXT, relief="flat")
            ent.pack(fill="x", ipady=7); entries[key] = ent
            form.columnconfigure(i%3, weight=1)
        def save():
            try:
                service.add_product(*(entries[k].get() for k in ("name","sku","price","cost","stock")), user_id=self.user["id"])
                messagebox.showinfo("Saved", "Product added.")
                self.products()
            except Exception as e: messagebox.showerror("Could not save", str(e))
        if self.role == "cashier":
            tk.Label(form, text="Cashier access is read-only for products.", bg=PANEL, fg=MUTED).grid(row=1, column=0, columnspan=3, sticky="w", padx=7, pady=7)
        else:
            self.button(form, "Save product", save).grid(row=1, column=2, sticky="e", padx=7, pady=7)
        tree = self.tree(("id","name","sku","price","cost","stock"), ("ID","Name","SKU","Price","Cost","Stock"))
        for p in service.list_products():
            tree.insert("", "end", values=(p["id"],p["name"],p["sku"] or "",p["price"],p["cost"],p["stock"]))

    def customers(self):
        self.clear(); self.title("Customers")
        form = tk.Frame(self.content, bg=PANEL, padx=12, pady=12); form.pack(fill="x")
        name = tk.Entry(form, width=30); phone = tk.Entry(form, width=22)
        for label, ent in [("Customer name",name),("Phone",phone)]:
            tk.Label(form,text=label,bg=PANEL,fg=MUTED).pack(side="left",padx=(4,7)); ent.pack(side="left",ipady=5,padx=(0,12))
        def save():
            try: service.add_customer(name.get(), phone.get()); self.customers()
            except Exception as e: messagebox.showerror("Error", str(e))
        self.button(form,"Save",save).pack(side="left")
        tree=self.tree(("id","name","phone","date"),("ID","Name","Phone","Added"))
        for c in service.list_customers(): tree.insert("","end",values=(c["id"],c["name"],c["phone"],c["created_at"]))

    def suppliers(self):
        self.clear(); self.title("Suppliers")
        form = tk.Frame(self.content, bg=PANEL, padx=12, pady=12); form.pack(fill="x")
        name = tk.Entry(form, width=24); phone = tk.Entry(form, width=18); email = tk.Entry(form, width=24)
        for label, ent in [("Supplier name", name), ("Phone", phone), ("Email", email)]:
            tk.Label(form, text=label, bg=PANEL, fg=MUTED).pack(side="left", padx=(4, 6)); ent.pack(side="left", ipady=5, padx=(0, 10))
        def save():
            try:
                service.add_supplier(name.get(), phone.get(), email.get(), "")
                messagebox.showinfo("Saved", "Supplier added."); self.suppliers()
            except Exception as e: messagebox.showerror("Error", str(e))
        if self.role != "cashier": self.button(form, "Save supplier", save).pack(side="left")
        tree = self.tree(("id", "name", "phone", "email", "total_purchases", "pending_balance"),
                         ("ID", "Supplier", "Phone", "Email", "Purchases", "Pending"))
        for row in service.list_suppliers():
            tree.insert("", "end", values=(row["id"], row["name"], row["phone"], row["email"],
                                             f"Rs. {row['total_purchases']:,.2f}", f"Rs. {row['pending_balance']:,.2f}"))

    def purchases(self):
        self.clear(); self.title("Stock purchases")
        suppliers = service.list_suppliers(); products = service.list_products()
        if not suppliers or not products:
            tk.Label(self.content, text="Add at least one supplier and one product in the web app first.", bg=BG, fg=MUTED).pack(anchor="w")
            return
        form = tk.Frame(self.content, bg=PANEL, padx=14, pady=14); form.pack(fill="x")
        supplier_map = {f"{sp['id']} - {sp['name']}": sp["id"] for sp in suppliers}
        product_map = {f"{pr['id']} - {pr['name']} (stock {pr['stock']})": pr["id"] for pr in products}
        tk.Label(form, text="Supplier", bg=PANEL, fg=MUTED).grid(row=0, column=0, sticky="w")
        sp_var = tk.StringVar(value=next(iter(supplier_map)))
        ttk.Combobox(form, textvariable=sp_var, values=list(supplier_map), state="readonly", width=35).grid(row=1, column=0, padx=8, pady=6)
        tk.Label(form, text="Product", bg=PANEL, fg=MUTED).grid(row=0, column=1, sticky="w")
        pr_var = tk.StringVar(value=next(iter(product_map)))
        ttk.Combobox(form, textvariable=pr_var, values=list(product_map), state="readonly", width=38).grid(row=1, column=1, padx=8, pady=6)
        tk.Label(form, text="Quantity", bg=PANEL, fg=MUTED).grid(row=0, column=2, sticky="w")
        qty = tk.Entry(form, width=10); qty.insert(0, "1"); qty.grid(row=1, column=2, padx=8, pady=6)
        tk.Label(form, text="Unit cost", bg=PANEL, fg=MUTED).grid(row=2, column=0, sticky="w")
        cost = tk.Entry(form, width=18); cost.grid(row=3, column=0, padx=8, pady=6)
        tk.Label(form, text="Amount paid", bg=PANEL, fg=MUTED).grid(row=2, column=1, sticky="w")
        paid = tk.Entry(form, width=18); paid.grid(row=3, column=1, padx=8, pady=6)
        def save():
            try:
                purchase_id = service.create_purchase(supplier_map[sp_var.get()],
                    [{"product_id": product_map[pr_var.get()], "quantity": qty.get(), "unit_cost": cost.get()}],
                    paid.get() or None, "Desktop purchase", self.user["id"])
                messagebox.showinfo("Purchase saved", f"Purchase #{purchase_id} saved and stock increased.")
                self.purchases()
            except Exception as e: messagebox.showerror("Purchase failed", str(e))
        if self.role != "cashier": self.button(form, "Save purchase", save).grid(row=3, column=2, padx=8)
        tree = self.tree(("id", "supplier_id", "total", "paid_amount", "created_at"), ("Purchase", "Supplier ID", "Total", "Paid", "Date"))
        from shop_core.db import connect
        with connect() as con:
            rows = con.execute("SELECT id,supplier_id,total,paid_amount,created_at FROM purchases ORDER BY id DESC LIMIT 100").fetchall()
        for row in rows: tree.insert("", "end", values=(row["id"], row["supplier_id"], f"Rs. {row['total']:,.2f}", f"Rs. {row['paid_amount']:,.2f}", row["created_at"]))

    def expenses(self):
        self.clear(); self.title("Expenses")
        form=tk.Frame(self.content,bg=PANEL,padx=12,pady=12); form.pack(fill="x")
        title=tk.Entry(form,width=28); amount=tk.Entry(form,width=16); note=tk.Entry(form,width=28)
        if self.role == "cashier":
            tk.Label(self.content, text="Cashier accounts cannot record expenses.", bg=BG, fg=MUTED).pack(anchor="w")
            return
        for label,ent in [("Title",title),("Amount",amount),("Note",note)]:
            tk.Label(form,text=label,bg=PANEL,fg=MUTED).pack(side="left",padx=(4,5)); ent.pack(side="left",ipady=5,padx=(0,10))
        def save():
            try: service.add_expense(title.get(),amount.get(),note.get()); self.expenses()
            except Exception as e: messagebox.showerror("Error",str(e))
        self.button(form,"Save expense",save).pack(side="left")
        tree=self.tree(("id","title","amount","note","date"),("ID","Title","Amount","Note","Date"))
        for e in service.list_expenses(): tree.insert("","end",values=(e["id"],e["title"],e["amount"],e["note"],e["created_at"]))

    def sale(self):
        self.clear(); self.title("Create a sale")
        products=service.list_products(); customers=service.list_customers()
        if not products:
            tk.Label(self.content,text="Add products before creating a sale.",bg=BG,fg=MUTED).pack(anchor="w"); return
        form=tk.Frame(self.content,bg=PANEL,padx=15,pady=15); form.pack(fill="x")
        tk.Label(form,text="Product",bg=PANEL,fg=MUTED).grid(row=0,column=0,sticky="w")
        product_var=tk.StringVar()
        product_map={f"{p['id']} - {p['name']} (stock {p['stock']})":p["id"] for p in products if p["stock"]>0}
        combo=ttk.Combobox(form,textvariable=product_var,values=list(product_map),state="readonly",width=48)
        combo.grid(row=1,column=0,padx=(0,12),pady=7,sticky="w")
        if product_map: combo.current(0)
        tk.Label(form,text="Quantity",bg=PANEL,fg=MUTED).grid(row=0,column=1,sticky="w")
        qty=tk.Entry(form,width=10); qty.insert(0,"1"); qty.grid(row=1,column=1,pady=7)
        tk.Label(form,text="Customer ID (optional)",bg=PANEL,fg=MUTED).grid(row=2,column=0,sticky="w")
        customer=tk.Entry(form,width=15); customer.grid(row=3,column=0,sticky="w",pady=7)
        def complete():
            try:
                if not product_var.get(): raise ValueError("No in-stock product available.")
                sale_id=service.create_sale([{"product_id":product_map[product_var.get()],"quantity":qty.get()}],customer.get() or None, user_id=self.user["id"])
                messagebox.showinfo("Sale complete",f"Sale #{sale_id} saved. Use the web app to download its PDF invoice.")
                self.refresh()
            except Exception as e: messagebox.showerror("Sale failed",str(e))
        self.button(form,"Complete sale",complete).grid(row=3,column=1,sticky="w",padx=8)
        tk.Label(self.content,text="Desktop checkout currently supports one product line per sale. Use the web app for multi-item checkout and PDF invoices.",bg=BG,fg=MUTED,wraplength=800).pack(anchor="w",pady=14)

    def reports(self):
        self.clear(); self.title("Sales reports")
        tree=self.tree(("id","total","profit","date"),("Sale ID","Total","Gross profit","Date"))
        for r in service.report_rows(): tree.insert("","end",values=(r["id"],f"Rs. {r['total']:,.2f}",f"Rs. {r['profit']:,.2f}",r["created_at"]))

if __name__ == "__main__":
    init_db()
    root=tk.Tk()
    app=ShopDesktop(root)
    root.mainloop()

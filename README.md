# ShopFlow — Shop Management System

A Python-based shop management application featuring a Flask web interface, a Windows desktop interface, and a shared SQLite database.

Built as a portfolio project to demonstrate practical software development, business workflows, inventory management, sales processing, and reporting.

> **Project Status:** Portfolio and source-code release. This repository is not a hosted live service or a security certification.

## Features

### Dashboard & Inventory
- Business dashboard with sales summaries
- Product inventory and stock tracking
- SKU/barcode lookup support
- Stock adjustments and tracking
- Low-stock alerts

### Sales & Customers
- Sales entry and invoice generation
- Customer profiles and purchase history
- Partial payments and pending balances
- Payment collection and customer-wise sales

### Suppliers & Purchases
- Supplier profiles and purchase history
- Stock purchases that update inventory
- Supplier balances and payment records
- Purchase invoices

### Reports & Administration
- Sales and monthly profit reports
- PDF and CSV report exports
- Expense tracking
- Admin, Manager, and Cashier roles
- Audit logs
- Database backup and restore tools

## Technology Stack

- **Language:** Python
- **Web Framework:** Flask
- **Database:** SQLite
- **Frontend:** HTML, CSS, JavaScript
- **PDF Generation:** ReportLab

## Project Structure

```text
ShopFlow/
├── shop_core/       # Database, business logic and backup modules
├── static/          # CSS and frontend assets
├── templates/       # HTML templates
├── web_app.py       # Flask web application
├── desktop_app.py   # Windows desktop application
├── requirements.txt
├── .env.example
└── README.md
```

## Requirements

- Python 3.11 or newer
- Windows 10/11 for the desktop interface

## Run the Web Application

Open PowerShell in the project folder:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python web_app.py
```

Open this address in your browser:

```text
http://127.0.0.1:5000
```

## Run the Desktop Application

With dependencies installed, open another PowerShell window in the project folder:

```powershell
python desktop_app.py
```

The desktop and web applications use the same local database. The initial administrator account is created through the application's setup flow.

## Configuration & Data Safety

- `.env.example` contains placeholder values only.
- Configure a strong, unique `SHOPFLOW_SECRET_KEY` through an environment variable when preparing a deployment.
- Never commit real `.env` files, `.flask_secret`, `shop.db`, database backups, customer records, or credentials.
- Keep private business data and backups in a secure location.

## Security & Deployment

This repository is intended for source-code review and portfolio presentation.

Do not expose Flask's development server directly to the public internet. A public deployment requires a production WSGI server, HTTPS, secure environment configuration, hosting hardening, monitoring, a tested backup and recovery plan, and independent security testing.

## Portfolio

ShopFlow demonstrates a multi-interface business management application with inventory, sales, customer and supplier workflows, reporting, and local data management.

Screenshots and a hosted demo can be added when they are available and safe to share.
## Application Preview

![ShopFlow Dashboard](Screenshot 2026-12-11 195118.png)

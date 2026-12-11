# ShopFlow — Shop Management System

ShopFlow is a Python Flask and SQLite shop-management project with a Windows desktop interface. The web and desktop applications use the same local database.

## Features

- Dashboard, sales analytics and low-stock alerts
- Product inventory, SKU/barcode lookup and stock adjustments
- Sales, customer balances, payments and invoices
- Customer profiles and purchase history
- Supplier profiles, stock purchases and supplier balances
- Expenses, sales reports and monthly profit reports
- PDF and CSV report exports
- Admin, Manager and Cashier roles
- CSRF checks for authenticated web POST actions
- Audit log and database backup/restore tools
- Windows desktop application with shared sign-in

## Requirements

- Windows 10/11 (for the desktop interface)
- Python 3.11 or newer

## Run locally

Open PowerShell in this folder and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
python web_app.py
```

Open `http://127.0.0.1:5000` in your browser. To launch the desktop interface, open another PowerShell window in this folder and run:

```powershell
python desktop_app.py
```

The initial administrator account is created through the application's setup flow. Desktop sign-in uses the same accounts.

## Configuration

`.env.example` contains placeholders only. Set a strong, unique `SHOPFLOW_SECRET_KEY` as an environment variable for deployment. Never commit a real `.env` file, `.flask_secret`, database, backups, customer records, or credentials.

## Data and backups

The application creates its local SQLite database (`shop.db`) and stores backups in `backups/`. These are intentionally excluded from this GitHub source package. Keep your own secure backups outside the repository.

## Security and deployment

This repository is a portfolio/source-code release, not a security certification or a production deployment. Do not expose Flask's development server directly to the public internet. A public deployment requires a production WSGI server, HTTPS, secure environment configuration, hosting hardening, monitoring, backup procedures and independent security/workflow testing.

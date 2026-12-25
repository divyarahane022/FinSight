# FinSight

FinSight is a personal finance tracker built with Flask, MySQL, Pandas and Chart.js. It includes account registration, transaction management, monthly budgets, recurring payments, reports, CSV export and account preferences.

## Requirements

- Python 3.11
- MySQL Server 8+
- VS Code and PowerShell (optional)

## Setup in VS Code

1. Open the FinSight project folder in VS Code.
2. Start MySQL Server. In MySQL Workbench, open and run database/schema.sql, then database/sample_data.sql.
3. Open a PowerShell terminal in the project folder and create and activate a virtual environment:

   ~~~powershell
   py -3.11 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ~~~

4. Install packages:

   ~~~powershell
   python -m pip install -r requirements.txt
   ~~~

5. Copy the environment example and edit the database password:

   ~~~powershell
   Copy-Item .env.example .env
   ~~~

   Set a private random SECRET_KEY, plus the correct DB_USER and DB_PASSWORD values in .env.
6. Start the app:

   ~~~powershell
   python app.py
   ~~~

7. Open http://127.0.0.1:5000 and register an account. Data belongs to the signed-in account. The seed file adds categories only, so no demo personal records are mixed into user data.

## Features and behaviour

- Passwords use Werkzeug password hashing. Private database queries use the user ID from the session, with ownership conditions on mutations.
- State-changing forms include a session-bound CSRF token. Queries use SQL parameters.
- Profile photos are validated and resized to WebP, stored under the ignored local instance folder, and served only to the signed-in account.
- Budgets have separate uniqueness rules for category and overall monthly targets. Spending comes from actual expense records.
- Pandas aggregates transaction history for dashboard and report charts. CSV export includes only the current account's transactions.
- Recurring items are processed on demand with the Process due items button. The endpoint takes row locks, records each occurrence, and advances its due date in the same database transaction. A repeated request cannot process the same due date twice. There is no background scheduler.
- Password reset requests show a development reset link in the success message. Connect an email provider before deploying publicly.
- Chart.js and Google Fonts are loaded from CDNs; chart rendering and remote fonts need internet access.

## Manual verification

1. Register, log out, sign back in, then try a duplicate registration and an incorrect password.
2. Add, edit, search, filter, sort and delete income and expenses. Compare totals on the dashboard.
3. Create overall and category budgets; add expenses until the 80% and 100% alerts appear.
4. Add a recurring item due today, process due items, and process again. The second run should not add a duplicate occurrence.
5. Change report ranges and export CSV.
6. Update profile and password. Register a second account and verify its records are separate.
7. Check the mobile layout at a narrow browser width.

## Project structure

- app.py: Flask routes and validation
- db.py: MySQL connection and query helpers
- database/: schema and category seed data
- templates/: Jinja screens
- static/css/ and static/js/: responsive design and Chart.js views

Before public deployment, disable Flask debug mode, use a strong secret, enable secure cookies behind HTTPS, configure email delivery for resets, and run behind a production WSGI server.

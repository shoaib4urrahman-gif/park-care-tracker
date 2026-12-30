# Park Care Tracker

A local web app for reporting and tracking maintenance issues in public parks and gardens. It implements the citizen, administrator, and maintenance staff workflows described in the project abstract and presentation.

## Start on Windows

From the parent workspace, open PowerShell and run the following. Use Python 3.10 or newer. The first install needs access to PyPI. SQLite comes with Python.

```powershell
Set-Location .\park-care-tracker
python -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe -m flask --app app run --host 127.0.0.1 --port 5000
```

Open [http://127.0.0.1:5000/](http://127.0.0.1:5000/). To stop the local server, press **Ctrl+C**. To start it again from this project folder, repeat the final command. If port 5000 is already occupied, use `--port 5001` and open [http://127.0.0.1:5001/](http://127.0.0.1:5001/).

## Add administrator and staff accounts

Run these commands in PowerShell from `park-care-tracker`. Each command prompts for a password and confirmation. Choose at least eight characters.

```powershell
& .\.venv\Scripts\python.exe -m flask --app app create-user parkadmin --role admin
& .\.venv\Scripts\python.exe -m flask --app app create-user caretaker --role staff
```

Citizens create their own accounts through **Create a citizen account** on the home page.

## Walk through the project

1. Sign in as a citizen. Choose **Report an issue**, enter a park and location, choose a category, describe the fault, and optionally attach a photo. Save the complaint ID.
2. Sign out and sign in as `parkadmin`. Open **Dashboard**, find the complaint, set its priority, and assign it to `caretaker`. The status changes to **Assigned**.
3. Sign out and sign in as `caretaker`. Open the assignment, enter a work remark, and select **Start work**. When the repair is complete, enter a resolution remark and select **Mark resolved**.
4. Open **Track complaint** and enter the original ID. The public page shows the status and dated remarks. The description and photo remain available to the reporting citizen, assigned staff member, and administrator.
5. To try merging, submit a second complaint for the same issue. As administrator, open the duplicate and enter the original ID under **Merge duplicate**. Either ID then tracks the original. Open **Reports** to see complaint totals, categories, and average resolution time.

## Project files

| Path | Purpose |
| --- | --- |
| `app.py` | Flask routes, validation, role permissions, and account creation |
| `schema.sql` | SQLite tables for accounts, complaints, and status history |
| `templates/` and `static/` | Responsive pages and styles |
| `instance/` | SQLite database and the local session key, created on first run and ignored by Git |

Email and SMS, maps, feedback ratings, multilingual support, and a municipal pilot are future work in the supplied materials. The Flask development server is configured here for local use.

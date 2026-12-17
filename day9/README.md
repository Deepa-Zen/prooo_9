# prooo_9
Daily Brief

Python script that emails a daily brief with the weather and top news. Runs on GitHub Actions.



output:

<img width="767" height="727" alt="image" src="https://github.com/user-attachments/assets/4b19d312-3523-49e1-9713-d581583c2454" />

Features
Current weather and today's forecast (Open-Meteo)
Top 2 international news (BBC)
Top 2 Indian news (The Hindu)
Email through Gmail
Daily run at 7:00 AM IST, plus manual run
No external Python packages or weather/news API keys
Project structure
.
├── day9/
│   └── main.py
└── .github/
    └── workflows/
        └── daily.yaml
Run locally

Needs Python 3.

bash
python day9/main.py

Without email variables, it only prints the brief.

To send email (PowerShell):

powershell
$env:GMAIL_ADDRESS="you@gmail.com"
$env:GMAIL_APP_PASSWORD="your-app-password"
$env:EMAIL_RECIPIENT="friend@example.com"
python day9/main.py
GitHub Actions setup
Turn on 2-Step Verification in your Google account and create an App Password.
In the repo, go to Settings → Secrets and variables → Actions and add:
Secret	Value
GMAIL_ADDRESS	Sender Gmail address
GMAIL_APP_PASSWORD	Gmail App Password
EMAIL_RECIPIENT	Receiver email address
Push to the default branch.
Test it: Actions → Daily Brief → Run workflow.
Configuration
City: change CITY in daily.yaml. Locally, set the CITY environment variable.
Time: change the cron value in daily.yaml. It is in UTC (30 1 * * * = 7:00 AM IST).
Notes
Scheduled runs can be delayed.
In public repos, GitHub disables scheduled workflows after 60 days without repository activity.
If any source or the email fails, the run is marked failed. Check the log.
Never commit your App Password to the code.

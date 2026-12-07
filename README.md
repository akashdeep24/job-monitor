# Job monitor

A small Python service that finds relevant job opportunities and sends new ones to Telegram. LinkedIn is the first source. Other sources can be added beside it.

It currently watches:

- Publicly indexed LinkedIn hiring posts, through a web search API
- LinkedIn job-alert emails that you forward into the service

It does not log in to LinkedIn, drive a browser, apply to jobs, message anyone, or send connection requests. Keyword rules decide what is relevant. There is no AI classifier.

## What it sends

Hiring posts:

```
NEW LINKEDIN HIRING POST

Role: React Native Developer
Company: ABC Technologies
Experience: 3–5 years
Location: Bangalore
Posted by: Hiring Manager

Source: LinkedIn Posts

Link: https://www.linkedin.com/posts/example
```

Job alerts:

```
NEW LINKEDIN JOB

Role: Python Backend Developer
Company: XYZ Technologies
Experience: Unspecified
Location: Remote – India

Source: LinkedIn Jobs

Link: https://www.linkedin.com/jobs/view/example
```

Missing experience is kept and shown as Unspecified. An unknown location is kept. Gurgaon and Gurugram are excluded. A remote role is still included when the company's headquarters are in Gurgaon. Delhi and Noida are not treated as Gurgaon.

A notification is marked sent only after Telegram accepts it. Failed sends stay unsent and are retried on the next run. The same URL is never sent twice, including after a restart.

## Setup

Requires Python 3.10+.

```bash
cd job_monitor
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`. Never commit that file.

Job titles and hiring phrases live in `search_settings.json`. Change that file, then restart the service.

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

Use one worker. SQLite is the record of what has already been sent, and a file lock keeps a second process from starting another scheduler.

Check the service:

```bash
curl http://127.0.0.1:8000/health
curl http://127.0.0.1:8000/config
```

`/config` returns the active search profile. It does not return the Telegram token or the search API key.

Run a discovery cycle immediately:

```bash
curl -X POST http://127.0.0.1:8000/monitor/run
```

The scheduler runs the same cycle on `SEARCH_INTERVAL_HOURS` (default 1) in `TIMEZONE` (default `Asia/Kolkata`). The first automatic run is one interval after startup.

## Telegram

1. Open Telegram and talk to [@BotFather](https://t.me/BotFather).
2. Send `/newbot`, follow the prompts, and copy the bot token into `TELEGRAM_BOT_TOKEN`.
3. Send any message to your new bot.
4. Open `https://api.telegram.org/bot<token>/getUpdates` and copy your `chat.id` into `TELEGRAM_CHAT_ID`.
5. Restart the service and call `POST /monitor/run`.

If the token or chat id is missing, opportunities are saved and the notification is retried after you add them.

## Hiring posts

The hiring-post monitor queries the Brave Search API for publicly indexed `linkedin.com/posts` pages. It does not open LinkedIn.

1. Create a key at [Brave Search API](https://brave.com/search/api/).
2. Set `SEARCH_PROVIDER=brave` and `SEARCH_PROVIDER_API_KEY`.
3. Leave `SEARCH_FRESHNESS=pw` to look at the past week. Duplicates are ignored on later runs.

Queries are built from `search_settings.json`: each search phrase, each job title combined with a hiring intent, and an India variant. `MAX_SEARCH_QUERIES` caps how many run per cycle. One failed query does not cancel the rest.

If a field is not present in the search snippet, it is stored as empty, `unspecified`, or `unknown`. The service does not fill in a company, author, date, or location it could not find.

## LinkedIn job alerts

Create the alerts yourself in LinkedIn. This service only reads the email text you give it.

1. On LinkedIn, open Jobs and create an alert for each title you care about.
2. Set the location to India, and include remote if you want those roles.
3. When an alert email arrives, send its subject and body to the ingest endpoint:

```bash
curl -X POST http://127.0.0.1:8000/alerts/ingest \
  -H 'Content-Type: application/json' \
  -d '{"subject":"Python Developer alert","body":"<paste the email here>"}'
```

The email is stored, parsed, filtered with the same rules as hiring posts, and notified. If a cycle is already running, parsing waits for the next hourly run.

`POST /alerts/ingest` is the mail boundary. A later Gmail API client can POST the same payload. This project does not connect to Gmail yet.

Keep the API on localhost. It has no authentication.

## Experience and location

| Setting | Default | Meaning |
| --- | --- | --- |
| `MIN_EXPERIENCE` | 3 | Lower bound of the preferred range |
| `MAX_EXPERIENCE` | 6 | Upper bound of the preferred range |
| `EXCLUDED_LOCATIONS` | `Gurgaon,Gurugram` | Cities that reject a non-remote role |
| `REMOTE_ENABLED` | `true` | Keep remote roles, including those whose company is based in an excluded city |

A stated range is kept when it overlaps the preferred range. `8+ years` is dropped. A post that never mentions experience is kept.

## Tests

```bash
cd job_monitor
python -m pytest
```

External search and Telegram calls are mocked.

## VPS

Install the project under `/opt/job_monitor`, create the virtualenv, and put the real `.env` next to it. Run one process:

```ini
[Unit]
Description=Job monitor
After=network.target

[Service]
WorkingDirectory=/opt/job_monitor
EnvironmentFile=/opt/job_monitor/.env
ExecStart=/opt/job_monitor/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Bind to `127.0.0.1`. Use an SSH tunnel or a private network when you want to call the API. Do not put this service on the public internet without adding authentication in front of it.

The SQLite file `job_monitor.db` is the source of truth. Back that file up. Scheduler jobs are in-memory; after a reboot the hourly loop starts again and SQLite prevents duplicate Telegram messages.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Process status |
| GET | `/opportunities` | Saved opportunities, `page` and `page_size` |
| GET | `/opportunities/{id}` | One opportunity |
| POST | `/monitor/run` | Run search, email parsing, and notifications now |
| GET | `/config` | Non-secret search settings |
| POST | `/alerts/ingest` | Store a LinkedIn job-alert email |

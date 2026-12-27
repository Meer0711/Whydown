# Use your company's data

Whydown only reads. It never changes your systems. There are three ways in.

| Way | Best for | Effort |
| --- | --- | --- |
| Upload files | Trying it, or reviewing a past outage | Minutes |
| Send JSON from a program | Tools without a direct connection | An hour or two |
| Connect live monitoring | Everyday use | About a day, including checks |

The 3D map is drawn from whatever you send. It holds only the parts you have, with your names. Select a part to rename it or change its shape.

## 1. Upload files

Choose **Add data**, then **Choose files**. Select these CSV files together. Only `metrics.csv` is required, but each extra file makes answers better.

| File | Columns | Why it helps |
| --- | --- | --- |
| `metrics.csv` | `time, service, metric, value` | Shows what is slow, failing or full |
| `calls.csv` | `caller, callee`, optional `background`, `error_rate`, `latency_ratio` | Lets Whydown follow a problem to its source |
| `logs.csv` | `time, service, level, message` | Explains why something failed |
| `changes.csv` | `time, service, kind, summary` | Links trouble to a release or a settings change |
| `services.csv` | `id, name, kind, role`, optional `partner`, `customers` | Friendly names and shapes |
| `normal.csv` | `service, metric, value` | Shows what a healthy day looks like |

- **Metrics:** `requests` (per second), `errors` (percent), `latency` (milliseconds), and `cpu`, `memory`, `connections`, `disk`, `backlog` (percent full).
- **Time:** `2027-01-15T09:30:00Z` or Unix time.
- **How much:** one hour is ideal, and it must include some normal time before the trouble. Up to 500 services and 25 MB.
- **A healthy day (`normal.csv`):** the easiest way is to export `metrics.csv` for the same hour on a good day and rename it. It matters when trouble began before your data does, or when a part always has a few errors.
- **Where customers arrive (`customers`):** write `true` for the parts customers use directly. Failed requests are counted there. Without it, Whydown counts at the parts that nothing else calls.
- **Shapes (`kind`):** website, gateway, login, search, shelf, sign, cart, checkout, payment, stock, delivery, message, calendar, video, files, database, memory, queue, service. Use `partner` for another company's service.

Whydown hides common passwords, keys, emails, phone and card numbers in log messages before saving them. It cannot recognise everything, so keep secrets out of your logs too.

## 2. Send JSON from a program

`POST /api/companies` with the same information:

```json
{ "name": "Acme", "metrics": [{ "time": "2027-01-15T09:30:00Z", "service": "orders", "metric": "errors", "value": 12.5 }],
  "calls": [{ "caller": "www", "callee": "orders" }], "logs": [], "changes": [], "services": [] }
```

The reply contains an `id`. Start an investigation with `POST /api/incidents` and `{ "company": "<id>" }`.

## 3. Connect live monitoring

Copy `config/live.example.json` to `config/live.json`, fill in your addresses, and set two values in `.env` next to `docker-compose.yml`:

```
WHYDOWN_LIVE_CONFIG=/config/live.json
WHYDOWN_PUSH_TOKEN=a-long-random-text
```

The built-in queries expect the names used by the OpenTelemetry Collector's `spanmetrics` and `servicegraph` connectors. If yours differ, replace them under `queries`. Memory, connections and similar have no common name, so add your own queries or remove those lines.

**Tell Whydown about each release** as the last step of your build:

```bash
curl -X POST https://your-whydown/api/live/changes -H "Authorization: Bearer $WHYDOWN_PUSH_TOKEN" \
  -H "Content-Type: application/json" -d '{"service":"orders","kind":"release","summary":"orders 4.2"}'
```

**With sign-in on, each company does this on the website.** Choose **Add data**, then fill in **Connect live monitoring**. The address must start with `https://` and be reachable from the internet, so protect it with an access key. Whydown tests it before saving, locks the key away, and shows an access key of its own for your alarms and builds. The settings file below is only for the person who runs the server.

**Long charts.** After connecting, the **Trends** page reads up to 30 past days from your Prometheus, as far as it kept them. The usual setting is 15 days; raise `--storage.tsdb.retention.time` to keep more. From then on Whydown reads once an hour and keeps the sums for 90 days (`WHYDOWN_TREND_DAYS`). Hours that were not measured stay empty. Without a live connection, uploads under the same company name add their hours.

**Let the alarm start the investigation.** In Prometheus Alertmanager:

```yaml
receivers:
  - name: whydown
    webhook_configs:
      - url: https://your-whydown/api/live/alert
        http_config: { authorization: { credentials: a-long-random-text } }
```

The reply holds a link to the running investigation. If your Prometheus keeps more than a week, Whydown compares with the same hour last week.

**Send answers to Slack or Teams.** Make an incoming webhook in Slack or a workflow webhook in Teams, and set `WHYDOWN_NOTIFY_URL` to its address. Treat that address like a password. Also set `WHYDOWN_PUBLIC_URL`, so the link in the message works.

## Turn on sign-in

```
WHYDOWN_ACCOUNTS=true
WHYDOWN_SETUP_CODE=a-long-random-text
WHYDOWN_PUBLIC_URL=https://your-whydown
```

Open the site, choose **Sign in**, and set up your workspace with the setup code. Then invite people by link. Viewers can look and ask, editors can also add data and investigate, and owners also manage people. The live system belongs to the first workspace. Always serve it over HTTPS: put a reverse proxy such as Caddy or nginx in front, and set `FORWARDED_ALLOW_IPS` to its address so that limits on wrong passwords count each visitor separately.

## From website to production: getting the best answers

1. **Start with one journey**, such as placing an order. Cover every part it touches: website, entrance, services, databases, queues and outside companies. A missing part is where a cause can hide.
2. **Use one name per part everywhere**: in metrics, logs, links and releases. Different names look like different parts.
3. **Record who calls whom.** This matters most, because it is how Whydown tells a cause from its effects.
4. **Send every release and settings change.** They are behind many outages.
5. **Measure how full things are**, not only speed and errors: memory, connections, disk and queues.
6. **Test it on a past outage** where you already know the cause, before trusting it with a new one.
7. **Then add the next journey.**

## Limits to know

- Without sign-in, anyone who can open the page can use it. Keep it inside your own network until you turn sign-in on and have its security reviewed.
- It recognises the kinds of failure listed in `domain/models.py`. For anything else it should say it is not sure, but treat every answer as advice for a person to check.
- Saved data is deleted after 30 days. Change this with `WHYDOWN_KEEP_DAYS`. Past answers, without their measurements, are kept for a year.

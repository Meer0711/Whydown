# Whydown

**Find out why an online service is down, explained in plain English.**

**[Try the live demo](https://getwhydown.vercel.app)** (recorded examples, no account needed)

When a website breaks, many alarms go off at once, but usually only one part is at fault. Whydown checks the parts one by one, follows the evidence to the source, and explains it so that anyone can understand. A person approves the fix.

![The 3D shop model with the faulty part in red](docs/screenshot.png)

## Try it

You need Docker.

```bash
docker compose up --build
```

Open http://localhost:8000. Then check that everything works:

```bash
docker compose exec api python -m whydown.check --url http://localhost:8000
```

Going live on a real server? Follow [docs/GO-LIVE.md](docs/GO-LIVE.md).

Without Docker, in two terminals:

```bash
cd backend && python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]" && uvicorn whydown.main:app --timeout-graceful-shutdown 2
```
```bash
cd frontend && npm install && npm run dev      # then open http://localhost:5173
```

No AI key is needed. To use an AI model, copy `backend/.env.example` to `backend/.env` and follow the notes inside. With Docker Compose, put the same lines in a `.env` file next to `docker-compose.yml`.

## Use your own company's data

The 3D map redraws itself from your data, so it shows only the parts your company has. Choose **Add data** in the app, or read [docs/CONNECT.md](docs/CONNECT.md).

- **Upload files:** CSV files exported from any monitoring tool
- **Send JSON** from a program
- **Connect live:** Prometheus and Loki, read-only. Builds can report releases, and alarms can start an investigation

Teams can also report what machines cannot see, such as a broken conveyor belt. Two simulated companies, an outdoor store and a clinic, are included to explore, and one that is more than a simulation:

**Fernhollow Market** is a small online shop in [`demo-shop/`](demo-shop) that really runs, with 11 programs, PostgreSQL and Redis. We broke it on purpose, for example with an update that never closes its database connections, and saved what its monitoring saw as CSV files. The shop is made up, but the outages and measurements are real. Its true causes are written down in `backend/whydown/samples/recorded.json`, and `python -m whydown.check` tests against them.

## What it can do

| | |
| --- | --- |
| **Overview** | One page with the status, failed requests, what needs attention, and the map |
| **Answer** | Names the cause in plain English, with strong, some or weak evidence, and shows its clues. If two separate problems hit at once, it names both |
| **Past trouble** | Explains outages that ended before anyone looked, and says so |
| **Honest gaps** | Missing data is marked "no data" on every map and list, never shown as healthy. The answer says when it had no healthy day to compare with |
| **Live view** | A connected system refreshes by itself, shows when it last did, and says when the connection is lost |
| **Trends** | Charts over 24 hours, 7, 30 or 90 days, compared with the period before. A connected system fills in up to 30 past days at once, then adds every hour. Uploads add their hours too |
| **Assistant** | A page to ask about a whole company: how things are, the last month, what fails most, past problems. Built-in rules answer by default. An AI model can, with its numbers and clues checked |
| **Your own layout** | Drag, resize, hide and restore the boxes on the overview |
| **Three maps** | The 3D map, a plain 2D map that highlights what a part relies on, and a searchable list |
| **Three views** | Simple, Business and Engineer show the same facts, with different things first |
| **Incidents** | Track who is working on each problem and how far they are. Alerts show what is new |
| **Check the fix** | Send fresh data after a fix, and it tells you whether the problem is gone |
| **Replay** | A slider moves the map back through the hour, so you can watch the trouble start and spread |
| **Impact** | Counts the customer requests that failed, and helps you estimate lost sales |
| **Ask** | Answers questions about the problem, using only what it found |
| **Coming up** | Warns when storage, memory or connections are steadily filling up |
| **Memory** | People mark answers right or wrong. The next similar problem shows what helped |
| **Reports** | Print or save as PDF, text, or a table of clues |
| **Messages** | Sends the answer to Slack or Microsoft Teams after an alarm |
| **Workspaces** | Optional sign-in, with viewers, editors and owners. Each workspace sees only its own data, connects its own monitoring, and can download or delete everything |
| **Public site** | Visitors try examples without an account and leave feedback. Sign-up by invitation, or open to all with a confirmed email |
| **Website check** | Tests any public website from the outside: name, connection, certificate, page and speed |
| **Big companies** | A searchable list replaces the map above 80 parts. Up to 500 parts |

## How it works

```mermaid
flowchart LR
  P[Browser: 3D shop] -->|start, follow live| A[API copies]
  A --> R[(Redis: jobs and live steps)]
  R --> W[Workers]
  W --> I[Investigator: LangGraph]
  I --> T[Telemetry: metrics, logs, calls, changes]
  I --> Q{Reasoner: rules or AI}
  A --> D[(PostgreSQL)]
  W --> D
```

The investigator looks at everything, chooses a part, inspects it, and repeats until it can conclude. The reasoner decides where to look and what the clues mean. It can be the built-in rules or an AI model. Either way, a conclusion that quotes a clue nobody collected is rejected.

## How it finds the cause without AI

The built-in method uses no AI model. It is statistics plus following a chain of cause and effect, and every step can be checked by hand. The numbers below are from a real recorded outage of our test shop (*Fernhollow Market, orders fail*).

**The gap to close:** monitoring says *what* is wrong in many places at once. It does not say *where it started*. In this outage five parts fail and the database shouts loudest, but the database is not to blame.

### 1. What is normal, and what is it now?

```
normal = median of a healthy day, or of the first 40% of the data if there is none
now    = median of the last 8 readings
```

The median is used instead of the average because one odd reading cannot move it. A part counts as

| State | Rule |
| --- | --- |
| Failing | at least 4% of its requests fail |
| Slow | `now / normal ≥ 1.5` for the response time |
| Nearly full | at least 90% of its memory, processor, storage or connections is used |
| No data | nothing was measured. Missing is never treated as zero |

*Here:* Stock room's errors went from 0% to 100%. The database's connections went from 1.7% to 100%.

### 2. When did it start?

```
threshold = (normal + now) / 2
onset     = the first of 3 readings in a row past the threshold
```

Three in a row, so that a single spike does not count as the beginning.

*Here:* the database was full at minute 5.2, and Stock room's errors began at 5.5.

### 3. Follow the trouble to its source

The parts and their calls form a graph. From a part in trouble, the search steps to the call below it that hurts most:

```
badness of a call = max( share of calls that fail, min((slowdown - 1) / 20, 0.5) )
```

*Here:* Website → Front door → Checkout → Stock room. Website, Front door and Checkout each fail only because something they call fails. That makes them victims, not suspects.

### 4. Score the suspects

Each kind of failure has clues that point to it, with fixed weights. For example, a recent update counts 2, and a matching programming error in the logs counts 2.5.

```
score = sum of the weights of the clues found
        + 1.5 if nothing this part relies on is failing
```

A suspect needs at least 2 points. The full table is `_RULES` in [evidence_reasoner.py](backend/whydown/investigation/evidence_reasoner.py).

| Suspect | Clues | Score |
| --- | --- | --- |
| Order database, no connections left | connections full 3 + log message 2.5 + 1.5 | **7.0** |
| Stock room, a bad update | updated just before 2 + error in the logs 2.5 + 1.5 | **6.0** |
| Product shelf, a bad update | error in the logs 2.5 + 1.5 | 4.0 |

### 5. Cause or effect?

The highest score alone would blame the database, and that is wrong. Connections do not open themselves: the parts that *use* a database open them. So if exactly one of those was changed shortly before the connections ran out (up to 10 minutes), that one is the cause and the full database is the effect.

```
minute 4.9   Stock room is updated
minute 5.2   the database has no connections left
minute 5.5   Stock room and Checkout start to fail
```

**Answer: the update broke Stock room.** That was the truth: the new version never closed its connections.

### 6. How sure is it?

```
certainty = min( 0.55 + 0.05 × score + 0.04 × lead over the next suspect, 0.97 )
          = 0.55 + 0.05 × 6.0 + 0.04 × (6.0 - 4.0) = 0.93
```

This number only sorts answers into strong, some and weak evidence. It is **not** a probability, so the app does not show it as one. Strong needs 0.85 or more *and* clues of at least two different kinds. This answer still says "some evidence", because it rests on one thing happening after another, which is a good clue but no proof.

**Where the weights come from:** they were set by hand and tested on practice outages. They were not learned from real incidents. That is the biggest limit of this method, and why real outages are needed to improve it.

| Folder | Job |
| --- | --- |
| `backend/whydown/domain` | The core ideas and interfaces. No framework code |
| `backend/whydown/investigation` | The investigation steps, both reasoners, and the plain-English wording |
| `backend/whydown/analysis` | Replay, impact, early warnings, questions, reports |
| `backend/whydown/accounts.py` | Workspaces, sign-in, roles |
| `backend/whydown/telemetry` | Company data, live monitoring, the statistics, and the practice shop |
| `backend/whydown/redact.py` | Removes passwords and personal details from logs |
| `demo-shop` | The real shop used for recordings |
| `backend/whydown/infrastructure` | Database, queue, live feed, rate limits |
| `backend/whydown/api` | The web API |
| `frontend/src/scene` | The 3D model |
| `frontend/src/ui` | The panel people read and click |

Design choices and their trade-offs are in [docs/DECISIONS.md](docs/DECISIONS.md).

## Results

2,400 practice outages plus 200 healthy periods per row. Reproduce with `python -m whydown.evaluation.benchmark --seeds 200`.

| Data quality | Method | Right part | Right part and cause | Said "not sure" | False alarms |
| --- | --- | --- | --- | --- | --- |
| Clean | Blame the loudest alarm | 82.0% | 24.9% | 0% | 0% |
| Clean | Whydown rules | 100% | 100% | 0% | 0% |
| Gaps, lost logs, misleading updates | Blame the loudest alarm | 77.8% | 23.9% | 0% | 0% |
| Gaps, lost logs, misleading updates | Whydown rules | 99.3% | 97.0% | 2.5% | 0% |

**Read these with care.** The practice outages and the rules were designed together, so the scores show that the method works on faults it was built for. They do not predict results on real systems. The simple method only guesses causes from recent updates, so the "right part" column is the fairer comparison.

**Load.** On one 2-core machine that also ran PostgreSQL, Redis and the load generator, with 2 API copies and 2 workers:

| Situation | Result |
| --- | --- |
| 800 visits, 100 at once | Everyone got an answer. Half waited 2 seconds or less, 95% under 5 |
| 2,000 visits, 1,000 at once | 1,999 got an answer, and one connection dropped. Half waited up to 23 seconds, 95% under 29 |
| Database restarted midway | 595 of 600 answered. The rest saw an error or a dropped connection |
| Queue switched off and wiped midway | People arriving in those seconds saw an error. Every investigation that was accepted finished |

The last two rows were measured on an earlier version.

## What it does not do yet

- **It has never seen a real company's data.** It was tested on a small real shop that we broke ourselves, on simulated companies, and through real Prometheus and Loki programs (`backend/tests/real_monitoring.py`).
- "Strong evidence" is not a probability. Nobody has measured yet how often strong answers are right on real systems. The Incidents page counts it as your team confirms answers.
- Two faults at once: in simulated pairs, nearly everything it named was real, and both were named in 93% of cases with clean data and 70% with gaps. Reproduce with `python -m whydown.evaluation.pairs`.
- Removing secrets from logs works by pattern and can miss unusual ones. Early warnings were checked on simple made-up trends.
- The Slack and Teams messages were tested with a stand-in, not with a real channel.
- There is no two-step sign-in yet.
- Emails were tested with a small mail server that speaks the real protocol, not with a real mail provider.
- An investigation looks at the last hour. The long charts show trends, but do not yet make the investigations better.
- The built-in assistant understands common questions, not every wording. An AI model has only been tested with stand-in replies.
- The AI reasoner is tested with stand-in replies, not yet scored with a real model.
- `scripts/update.sh` and `scripts/restore.sh` were tested with the real PostgreSQL programs, but with a stand-in for Docker.
- Docker Compose was tested with stand-in base images, because the official ones could not be downloaded in the build environment. The Kubernetes file has not been run on a cluster.
- Browser tests cover Chromium only. Safari, Firefox and Windows have not been tested.
- Sign-in is off by default. No outside expert has checked its security, so get a review before putting private data on the public internet.

## Checks

```bash
cd backend && ruff check . && mypy && pytest
cd frontend && npm test && npm run build
npx playwright install chromium && npm run e2e    # the real app in a real browser
```

This project was built with substantial help from Claude, an AI assistant.

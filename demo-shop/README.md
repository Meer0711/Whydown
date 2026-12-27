# Fernhollow Market

A small online shop that really runs, so that it can really break. Eleven programs talk over HTTP and share a PostgreSQL database and a Redis. Each part measures itself every 10 seconds. A part that is killed simply stops writing.

`record.py` starts the shop, sends it customers, breaks it halfway through, and saves what the monitoring saw as CSV files. Error messages are the ones Python, PostgreSQL and the programs wrote themselves. Only the names of the parts, the release notes and a few of the shop's own messages were written by hand.

| Story | What we did to it |
| --- | --- |
| leaky-release | An update to Stock opens a database connection for every order and never closes it |
| just-recovered | The same outage, seen after the update was rolled back |
| after-the-fix | The same shop, calm again |
| bad-release | An update to the shelf forgets that some products have no offer |
| memory-leak | The basket never frees memory, hits its limit and dies |
| slow-courier | The outside courier takes 5 seconds to answer |
| crash | The payments program is killed |
| stuck-emails | One unreadable message blocks the email queue |
| two-problems | Search gets a wrong setting, and the courier becomes slow |
| rush | Thirteen times as many visitors |
| busy-day | Twice as many visitors, and nothing is wrong |
| healthy | An ordinary day |

**Differences from a real company:** ten minutes instead of an hour, one computer instead of many, and random visitors.

To record it again, you need Linux, PostgreSQL, Redis and `pip install uvicorn starlette httpx asyncpg redis`. Then run `./record_all.sh recordings` and `python pack.py recordings`.

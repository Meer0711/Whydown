# From your computer to a live site

Do these in order. Each step ends with a check, so you know it worked before you go on.

## 1. Run it on your own computer

1. Install Docker Desktop from docker.com and start it. On Windows, accept the WSL 2 option and restart if asked.
2. Unzip the project. Open a terminal in the `whydown` folder. On Windows: open the folder, click the address bar, type `powershell`, press Enter.
3. Run `docker compose up --build --detach`. The first time takes several minutes.
4. **Check:** every line must say `ok`.
   ```
   docker compose exec api python -m whydown.check --url http://localhost:8000
   ```
5. Open http://localhost:8000.

If port 8000 is taken, change `127.0.0.1:8000:8000` to `127.0.0.1:8080:8000` in `docker-compose.yml`, and open port 8080 instead.

## 2. Try it with files, as a company would

1. Unzip `fernhollow-company-data.zip`.
2. Choose **Add data**, type a company name, choose **Choose files**, and select all CSV files in `1-orders-fail`.
3. **Check:** choose **Find out what is wrong**. The answer must be "A new update broke Stock room".
4. Choose **Approve this fix**, **We applied it**, **Choose files**, and select the files in `2-after-the-fix`.
5. **Check:** it says the fix worked. Repeat this in Safari and Firefox. Only Chromium was tested automatically.

## 3. Get what a public site needs

- **A server.** A small Linux server with 2 processors and 4 GB of memory is enough to start. Install Docker on it. Open only ports 22, 80 and 443.
- **A domain name.** Point it to the server's address with a DNS "A" record.
- **A mail provider**, so people can confirm their account and choose a new password. Any provider that gives you SMTP details works. Set up the SPF and DKIM records it asks for, or your emails land in spam.

## 4. Put it on the internet

1. Copy the project to the server, then:
   ```
   cp .env.production.example .env
   openssl rand -hex 24      # run it once for each secret, and paste the results into .env
   docker compose -f docker-compose.production.yml up --build --detach
   ```
   If a setting is missing or unsafe, it refuses to start. `docker compose -f docker-compose.production.yml logs api` says what to fix.
2. Save a copy of the filled-in `.env` somewhere safe, away from the server.
3. Open your domain. The padlock must show. Choose **Sign in**, **Set up a new workspace**, and use your setup code. **Do this first.** The first workspace belongs to you, and only you see the feedback.
4. **Check:**
   ```
   docker compose -f docker-compose.production.yml exec api python -m whydown.check --url https://your-domain --email you@example.com
   ```
5. **Check the email:** sign out, choose **Forgot your password?**, and see that the link arrives and works.

## 5. Know when something breaks

1. Make a free account at an uptime service such as UptimeRobot or Better Stack.
2. Let it open `https://your-domain/status` every minute or five, and email you when it fails. That address also fails when the database, the queue or the workers have stopped.
3. **Check:** run `docker compose -f docker-compose.production.yml stop worker`, wait for the email, then start it again with `start worker`.

## 6. Backups

A copy of the database is saved every day in `backups`, and copies are kept for 14 days.

1. **Check that they work, before you need one:**
   ```
   ls -l backups
   ./scripts/restore.sh backups/THE-NEWEST-FILE.dump
   ```
2. Copy the folder to another place regularly, for example with your provider's server snapshots. A backup on the same server does not help if the server is gone.

## 7. Let people in

**Start with invitations.** For each company, run this and send them the link. It works once.
```
docker compose -f docker-compose.production.yml exec api python -m whydown.invite
```
**Later, open it to everyone:** set `WHYDOWN_SIGNUP=open` in `.env` and start again. New people confirm their email first.

Visitors without an account can already open the examples, practise, and send you feedback. You read it on your account page, and it is also emailed to you.

## 8. Before anyone else's data goes in

- [ ] Someone other than you has reviewed the security. Automated tests are not a review.
- [ ] Someone qualified has read the **Privacy and terms** page (`frontend/src/ui/Legal.tsx`). It is a plain draft, not legal advice. Your country may ask for more.
- [ ] The first company agreed in writing to what data you receive.
- [ ] You compared Whydown's answers with a few past outages whose causes that company knows.
- [ ] If you turn on an AI model, know that clues from the logs are sent to its provider. The privacy page then says so by itself.

## 9. Updating later

Copy the new files over the old ones, but keep `.env` and `backups`. Then run `./scripts/update.sh`. It saves a copy first, tests the new version, and goes back to the old one if that fails.

## If something goes wrong

| What you see | What to do |
| --- | --- |
| "Cannot connect to the Docker daemon" | Start Docker Desktop and wait until it is running |
| The page does not open | `docker compose ps` shows which part is not healthy. `docker compose logs api` shows why |
| A file is rejected | The message names the file, the line and the problem |
| Someone gets no email | Look in spam, then in `logs api`. The mail settings in `.env` are the usual cause |
| A forgotten password without email | `docker compose -f docker-compose.production.yml exec api python -m whydown.reset_password you@example.com` |
| Live connections stopped after a move | The new server needs the same `WHYDOWN_SECRET_KEY`. Otherwise each company connects again |
| "used by a newer Whydown" | You started an older version. Start the newer one, or restore an older backup |

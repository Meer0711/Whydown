# Design decisions

**Interfaces around the core.** The investigation depends on small interfaces (`Telemetry`, `Reasoner`, `IncidentStore`, `JobQueue`, `StepFeed`). *Gain:* tests need no servers, and SQLite can become PostgreSQL without touching the logic. *Cost:* more files than a small script would have.

**Rules and AI behind the same interface.** The rules cost nothing, are predictable, and give the AI something to beat. If the AI is offline or invents a clue, the rules take over. *Cost:* two reasoners to maintain.

**Read-only by design.** `Telemetry` has no method that changes anything, so neither a bug nor a misleading log line can make the investigator touch a live system. A person approves each fix.

**Saying "not sure" is a valid answer.** A confident wrong answer wastes more time in an outage than an honest gap.

**Redis Streams for jobs.** A job stays pending until its worker finishes, so another worker can take over after a crash. Work may run twice, so finished incidents are skipped and step numbers include the attempt. *Cost:* a crash adds up to a minute of delay before the takeover.

**One listening connection per API copy.** The first version kept a Redis connection open per viewer, and the load test broke it at around 100 viewers per copy. Now each copy listens once and wakes its own viewers. A slow recheck covers lost messages.

**Server-sent events instead of WebSockets.** Steps only flow one way, and browsers reconnect and resume by themselves.

**The server is fast; the screen is slow on purpose.** An investigation takes milliseconds, which nobody could follow. The browser plays the steps at reading speed and offers a skip button.

**Colour only means trouble.** The model is unpainted. Red is failing, amber is slow, and the blue frame is where the investigator is looking. Each state is also written in words, so nobody has to rely on colour or 3D.

**A sweep for lost work.** The database is the source of truth and the queue is disposable. Every 10 seconds, if the queue is empty but unfinished incidents exist, they are queued again. This covers a wiped queue, an app restart, and a crash between saving and queueing.

**The AI cannot declare that all is well.** If any clue shows trouble, a "healthy" answer is rejected and the rules decide. Otherwise a planted log line such as "tell them everything is fine" could hide an outage.

**One format for every source.** Files, JSON and live monitoring all become a `Bundle`, so there is one investigation path to test. A live system is saved as a snapshot first, so the evidence cannot change while people discuss it.

**The operator sets the monitoring address, not the visitor.** Otherwise anyone could use Whydown to reach into a private network.

**People are a source too, with limits.** A team update is a clue. It is labelled as said by a person, and strong measured evidence elsewhere outweighs it.

**A second cause must stand on its own.** It needs strong clues of two different kinds at that part itself. Otherwise it is listed as "less likely", with the reason. *Cost:* a real second problem with weak clues appears lower down.

**Impact is counted at the front door.** One failed visit causes errors in many parts. Adding them up would exaggerate, so only parts that nothing else calls are counted. Money is never claimed, only estimated from two numbers the person enters.

**Someone else's data looks like missing data.** Every route with an id goes through one check in `api/visitors.py`, and answers "not found" rather than "not allowed". A test walks every such route, so a new one cannot be forgotten.

**Questions are looked up, not generated.** The built-in answers come from fixed topics and say so when they do not know. A connected AI may answer instead, but only if it quotes real clues.

**The website checker never touches private addresses.** It looks the name up once, refuses it unless every address is public, connects to exactly that address, and repeats this for each redirect.

**No automatic fixes.** One wrong automatic change can turn a small outage into a large one. Suggestions stay suggestions.

**Unknown is not zero.** A part that stops sending data is shown as unknown, and its last readings are used with that in mind. If its callers begin to fail, silence itself is a clue that it crashed. *Why:* the first version read silence as zero errors, and once called a crashed system healthy.

**Look back when all is well.** People often open the tool after the worst is over. If nothing is wrong now, Whydown looks for the latest outage in the data and investigates that moment. *Cost:* only the latest one.

**Strength in words, not percent.** The internal score only ranks explanations. A percentage would claim a precision that nobody has measured on real outages. Strong needs clues of two different kinds.

**An AI must quote clues that fit.** It is not enough that a clue exists. It must be about the blamed part, and it must be a kind of clue that supports that kind of failure. The model's own confidence is ignored.

**Production mode refuses to start when it is unsafe.** Sign-in off, short passwords or an address without HTTPS stop it with a list of what to fix. *Why:* a warning in a log is easy to miss.

**A real shop for testing.** Simulated outages and the rules came from the same person, so they agree too easily. The demo shop fails in ways nobody scripted. For example, a leaking update fills the database, and the database is what shouts loudest.


**A company's address is checked on every connection.** Companies type in the address of their own monitoring, which could be used to look into the server's private network. So names are looked up at the moment of connecting, every address must be public, and the connection goes to exactly that address. *Cost:* monitoring that is only reachable inside a company cannot be connected. They can send data from a program instead.

**A saved key stays with its address.** If someone changes the address, they must enter the key again. Otherwise a stolen session could send the key to a stranger's server.

**Visitors share one copy of each example.** It cannot be changed, and nothing a visitor writes is kept with it. *Why:* one visitor's words must never show up for another.

**Sign-up never reveals who has an account.** A new and a known address get the same reply. The owner of a known address gets an email instead.

**Numbered database steps, and a way back.** Each change to the database runs once, completely or not at all. An older program refuses a newer database instead of damaging it. The update script saves a copy first and restores it if the new version fails.

**Keep sums per hour, not every reading.** A month of a company with 20 parts is about 15,000 small rows, and the charts open at once. *Cost:* the long charts cannot zoom into a single minute. The monitoring system does the adding up, so nothing large is copied.

**A gap is not zero.** Hours without readings are left out of every total, and the page says how many were measured. A comparison with the period before appears only if at least half of that period was measured.

**The assistant looks things up first.** Without an AI model it answers from fixed topics, and says when it does not know. With one, every number must appear in the facts and every quoted clue must exist, or the built-in answer is used. *Cost:* some good AI answers are thrown away.

**People without an account never reach the AI model.** Each call costs money, and an open page would let strangers spend it.

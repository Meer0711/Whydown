# Learn this project well enough to defend it

Claude wrote most of this code. Before it goes on a resume, be able to explain and change it without help. An interviewer will ask "why did you do it this way?" within minutes. Plan on about seven sessions of two hours.

## Session 1: See it work
Run it. Open `http://localhost:8000/docs`, start an incident by hand, and read the steps it returns.
**Explain aloud:** why is the part with the loudest alarm often not the cause?

## Session 2: The core
Read `domain/models.py`, `domain/ports.py`, then `domain/scenarios.py`.
**Do:** add a 13th fault of your own. Run the benchmark. If it fails, find out why.

## Session 3: The investigator
Read `investigation/graph.py`, then `evidence_reasoner.py`.
**Explain aloud:** what stops it looping forever? What does `is_grounded` protect against?
**Do:** `delivery-certificate` is the weakest fault on the hard set, at about 70%. Work out why before changing anything. (Hint: which clue disappears?)

## Session 4: The AI
Read `ai_reasoner.py`. Run a free local model with Ollama and set `WHYDOWN_AI_MODEL`.
**Do:** extend the benchmark to score the AI against the rules, including time per answer. This result is new, and it is yours.

## Session 5: Many users
Read `service.py` and `infrastructure/redis_streams.py`.
**Explain aloud:** what happens if a worker dies halfway? Why might a job run twice, and why is that safe?
**Do:** start two workers, run `deploy/loadtest.py`, kill one, and watch.

## Session 6: A real system
Read `telemetry/company.py`, `telemetry/live.py` and `docs/CONNECT.md`.
**Explain aloud:** why is every source turned into one `Bundle` first? Why can a visitor not type in the monitoring address?
**Do:** run the OpenTelemetry Demo, connect Whydown to its Prometheus, and switch on one of its built-in faults. The queries will probably need changes.
**This is the step that turns a good demo into a strong project.** Keep notes on what broke, because that is your interview story.

## Session 7: Private workspaces
Read `api/visitors.py`, `accounts.py` and `tests/test_teamwork.py`.
**Explain aloud:** why are session keys stored as hashes? Why answer 404 instead of 403? What is the website checker's biggest risk?
**Do:** add a route that takes a company id but forget the check. See which test catches it.

## Questions to be ready for
1. Why not send all the logs to an AI model and ask what is wrong?
2. Why is a 100% score on your own test data not impressive?
3. When would you not use a queue?
4. What would you measure in the first week with real users?
5. Which part did you change, and what did you learn?

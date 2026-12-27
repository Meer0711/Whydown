"""Use cases: start an investigation, run it, approve a fix. Knows nothing about HTTP."""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence

from whydown.domain.models import Incident, IncidentStatus, Step, StepKind
from whydown.domain.ports import IncidentStore, Job, JobQueue, Reasoner, StepFeed, Telemetry
from whydown.domain.scenarios import BY_ID
from whydown.investigation.graph import Investigator

log = logging.getLogger("whydown")
MAX_ATTEMPTS = 3
PULSE_SECONDS = 15.0
SWEEP_SECONDS = 10.0
LOST_AFTER_SECONDS = 10.0
RECONNECT_SECONDS = 1.0
GAVE_UP = "Something went wrong on our side. Please try again."
ID_SHAPE = re.compile(r"[0-9a-f]{32}")
FINISHED = (IncidentStatus.DIAGNOSED, IncidentStatus.RESOLVED, IncidentStatus.FAILED)


class UnknownScenario(ValueError): ...


class IncidentNotFound(LookupError): ...


class NotReady(RuntimeError): ...


class TooBusy(RuntimeError): ...


class IncidentService:
    def __init__(
        self,
        store: IncidentStore,
        queue: JobQueue,
        feed: StepFeed,
        telemetry_for: Callable[[Incident], Awaitable[Telemetry]],
        reasoner: Reasoner,
        fallback: Reasoner,
        max_waiting: int,
        keep_days: int = 30,
        clean_up: Callable[[], Awaitable[None]] | None = None,
        when_answered: Sequence[Callable[[Incident], Awaitable[None]]] = (),
        is_visitor: Callable[[Incident], bool] = lambda _: False,
    ) -> None:
        self._store, self._queue, self._feed = store, queue, feed
        self._telemetry_for = telemetry_for
        self._investigator = Investigator(reasoner, fallback)
        self._for_visitors = Investigator(fallback, fallback)
        self._max_waiting, self._keep_days, self._clean_up = max_waiting, keep_days, clean_up
        self._when_answered, self._is_visitor = when_answered, is_visitor

    async def start(
        self,
        scenario: str,
        seed: int,
        idempotency_key: str | None = None,
        company: str | None = None,
        workspace: str = "",
        place: str = "",
        alarm: bool = False,
    ) -> Incident:
        """Investigate a practice problem, or a company's saved data if `company` is given."""
        if company is None and scenario not in BY_ID:
            raise UnknownScenario(scenario)
        if await self._queue.depth() >= self._max_waiting:
            raise TooBusy
        now = time.time()
        fresh = Incident(
            id=uuid.uuid4().hex,
            scenario=scenario,
            seed=seed,
            company=company,
            created_at=now,
            updated_at=now,
            workspace=workspace,
            place=place,
            alarm=alarm,
        )
        fresh.states = list(await (await self._telemetry_for(fresh)).states())
        incident = await self._store.add(fresh, idempotency_key)
        # A repeated request may follow one that was saved but never queued, so queue it again.
        # Workers skip anything already finished, which makes a duplicate harmless.
        if incident.status == IncidentStatus.QUEUED:
            await self._queue.put(incident.id)
        return incident

    async def get(self, incident_id: str) -> Incident:
        incident = await self._store.get(incident_id) if ID_SHAPE.fullmatch(incident_id) else None
        if incident is None:
            raise IncidentNotFound(incident_id)
        return incident

    async def approve_fix(self, incident_id: str) -> Incident:
        """Record a person's approval. In the demo shop this ends the incident.

        Nothing is changed on any real system: the telemetry port has no way to do that.
        """
        incident = await self.get(incident_id)
        if incident.status == IncidentStatus.RESOLVED:
            return incident
        if incident.status != IncidentStatus.DIAGNOSED or not incident.diagnosis or not incident.diagnosis.fix:
            raise NotReady
        return await self._move(incident, IncidentStatus.RESOLVED)

    async def work(self, worker: str, slots: int) -> None:
        """Take jobs until cancelled, running up to `slots` investigations at a time."""
        gate, running = asyncio.Semaphore(slots), set[asyncio.Task[None]]()
        sweeper = asyncio.create_task(self._sweep_forever())
        try:
            while True:
                try:
                    await self._take_jobs(worker, gate, running)
                except Exception:
                    # The queue restarted or the network dropped. Keep trying: a worker that stops
                    # quietly looks healthy while every investigation hangs.
                    log.exception("lost the job queue, reconnecting")
                    await asyncio.sleep(RECONNECT_SECONDS)
        finally:
            sweeper.cancel()
            await asyncio.gather(sweeper, *running, return_exceptions=True)

    async def _take_jobs(self, worker: str, gate: asyncio.Semaphore, running: set[asyncio.Task[None]]) -> None:
        await gate.acquire()
        try:
            async for job in self._queue.take(worker):
                task = asyncio.create_task(self._run(job))
                running.add(task)
                task.add_done_callback(running.discard)
                task.add_done_callback(lambda _: gate.release())
                await gate.acquire()
        finally:
            gate.release()

    async def sweep(self) -> int:
        """Restart incidents that lost their job, for example because the queue was wiped.

        If the queue still holds any job, nothing is lost: the work is waiting or running.
        """
        if await self._queue.depth() > 0:
            return 0
        lost = await self._store.unfinished(time.time() - LOST_AFTER_SECONDS, limit=500)
        for incident_id in lost:
            await self._queue.put(incident_id)
        return len(lost)

    async def _sweep_forever(self) -> None:
        next_clean = 0.0
        while True:
            try:
                await self._queue.here()
                await self.sweep()
                if time.time() >= next_clean:
                    too_old = time.time() - self._keep_days * 86_400
                    await self._store.forget(too_old)
                    if self._clean_up:
                        await self._clean_up()
                    next_clean = time.time() + 3600
            except Exception:
                log.exception("sweep failed, trying again later")
            await asyncio.sleep(SWEEP_SECONDS)

    async def _run(self, job: Job) -> None:
        pulse = asyncio.create_task(self._pulse(job))
        try:
            incident = await self._store.get(job.incident_id)
            if incident is None or incident.status in FINISHED:
                await job.done()  # a duplicate delivery; the work was already completed
                return
            incident.attempt += 1
            if incident.attempt > MAX_ATTEMPTS:
                await self._give_up(incident)
                await job.done()
                return
            await self._move(incident, IncidentStatus.INVESTIGATING)
            incident.evidence = []
            # An AI model costs money for every question, so people without an account get the built-in rules.
            investigator = self._for_visitors if self._is_visitor(incident) else self._investigator
            async for step in investigator.run(await self._telemetry_for(incident)):
                incident.evidence += step.evidence
                if step.diagnosis:
                    # Save before telling anyone, so whoever sees the verdict can approve it at once.
                    incident.diagnosis = step.diagnosis
                    await self._move(incident, IncidentStatus.DIAGNOSED)
                    await self._tell(incident)
                await self._feed.publish(incident.id, incident.attempt, step)
            await job.done()
        except Exception:
            log.exception("investigation %s failed", job.incident_id)
            await job.failed()
        finally:
            pulse.cancel()

    async def _tell(self, incident: Incident) -> None:
        """Extras such as messages must never cost anyone their answer."""
        for tell in self._when_answered:
            try:
                await tell(incident)
            except Exception:
                log.exception("a follow-up to %s failed", incident.id)

    @staticmethod
    async def _pulse(job: Job) -> None:
        while True:
            await asyncio.sleep(PULSE_SECONDS)
            try:
                await job.still_working()
            except Exception:
                log.warning("could not report progress on %s", job.incident_id)

    async def _give_up(self, incident: Incident) -> None:
        await self._move(incident, IncidentStatus.FAILED)
        step = Step(seq=1, kind=StepKind.ERROR, plain=GAVE_UP)
        await self._feed.publish(incident.id, incident.attempt, step)

    async def watch(self, incident: Incident, after: str) -> AsyncIterator[tuple[str, Step] | None]:
        """Live steps, or just the saved result once the step history has expired."""
        if incident.status in FINISHED and not await self._feed.has(incident.id):
            d = incident.diagnosis
            step = (
                Step(
                    seq=1,
                    kind=StepKind.VERDICT,
                    service=d.service,
                    plain=f"{d.headline}.",
                    evidence=tuple(incident.evidence),
                    diagnosis=d,
                )
                if d
                else Step(seq=1, kind=StepKind.ERROR, plain=GAVE_UP)
            )
            yield f"{max(incident.attempt, 1)}-1", step
            return
        async for item in self._feed.follow(incident.id, after):
            yield item

    async def check(self) -> None:
        """Raise if the database or the queue cannot be reached."""
        await self._store.get("0" * 32)
        await self._queue.depth()

    async def is_working(self) -> bool:
        """Whether any worker showed a sign of life in the last minute."""
        return await self._queue.anyone_there()

    async def _move(self, incident: Incident, status: IncidentStatus) -> Incident:
        incident.status, incident.updated_at = status, time.time()
        await self._store.save(incident)
        return incident

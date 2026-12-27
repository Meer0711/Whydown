"""Everything the app says out loud. Keeping the words here makes them easy to improve."""

from __future__ import annotations

from whydown.domain.models import CauseKind, Fix

HEADLINES: dict[CauseKind, str] = {
    CauseKind.BAD_RELEASE: "A new update broke {name}",
    CauseKind.BAD_CONFIG: "A wrong setting broke {name}",
    CauseKind.MEMORY_FULL: "{name} ran out of memory",
    CauseKind.CPU_OVERLOAD: "{name} has too much work to do",
    CauseKind.CONNECTIONS_FULL: "{name} has no free lines left",
    CauseKind.DISK_FULL: "{name} has run out of storage space",
    CauseKind.TRAFFIC_SURGE: "Too many visitors arrived at once",
    CauseKind.PARTNER_OUTAGE: "{name}, an outside company, is having problems",
    CauseKind.CERTIFICATE_EXPIRED: "The security certificate for {name} expired",
    CauseKind.NETWORK_FAULT: "The connection to {name} keeps dropping",
    CauseKind.QUEUE_STUCK: "Messages are stuck at {name}",
    CauseKind.WENT_SILENT: "{name} stopped responding",
    CauseKind.TEAM_REPORT: "The {name} team reported a problem",
    CauseKind.HEALTHY: "Everything is working normally",
    CauseKind.UNKNOWN: "I could not find a clear cause",
}

EXPLANATIONS: dict[CauseKind, str] = {
    CauseKind.BAD_RELEASE: "The trouble began right after {name} was updated. It is like a shop changing its till "
    "and finding the new one rejects cards.",
    CauseKind.BAD_CONFIG: "Someone changed a setting on {name}, and it now looks for something that is not there. "
    "It is like writing the wrong address on a parcel.",
    CauseKind.MEMORY_FULL: "{name} filled up its short-term memory, so it slows down and drops things. "
    "It is like a desk so covered in paper that nobody can work.",
    CauseKind.CPU_OVERLOAD: "{name} is working flat out and still falling behind. "
    "It is like one cook trying to serve a full restaurant.",
    CauseKind.CONNECTIONS_FULL: "{name} can only talk to so many callers at once, and every line is busy. "
    "It is like calling a help desk and always getting the engaged tone.",
    CauseKind.DISK_FULL: "{name} has nowhere left to write new information, so saving fails. "
    "It is like a notebook with no blank pages.",
    CauseKind.TRAFFIC_SURGE: "Nothing is broken. Far more people than usual came in through the front door "
    "at the same moment, and it cannot let them in fast enough.",
    CauseKind.PARTNER_OUTAGE: "Your own system is fine. It relies on {name}, and {name} is answering slowly or not at all. "
    "Only they can repair it, but you can soften the effect.",
    CauseKind.CERTIFICATE_EXPIRED: "{name} proves its identity with a certificate, and that certificate passed its end date. "
    "It is like a passport that expired last night: nothing else is wrong, but nobody lets it through.",
    CauseKind.NETWORK_FAULT: "{name} is healthy, but messages to it get lost on the way. "
    "It is like a good phone on a bad line.",
    CauseKind.QUEUE_STUCK: "One bad message is blocking everything behind it. "
    "It is like a jammed letter at the front of a sorting machine.",
    CauseKind.WENT_SILENT: "{name} stopped sending any measurements, and the parts that need it began to fail. "
    "It has probably crashed. It is like a colleague who suddenly stops answering the phone.",
    CauseKind.TEAM_REPORT: "The people who run {name} say something is wrong there, and no machine shows a stronger cause. "
    "It is like a shop assistant telling you that the delivery never came.",
    CauseKind.HEALTHY: "I checked every part. Nothing is slow, failing or full, so no action is needed.",
    CauseKind.UNKNOWN: "Something is wrong, but the clues do not point clearly to one place. "
    "I would rather say so than guess. A person should look next.",
}

FIXES: dict[CauseKind, Fix] = {
    CauseKind.WENT_SILENT: Fix(
        title="Check whether it is running",
        detail="See if {name} is still running, and restart it if not. Then read its last messages to learn why.",
        risk="Low. It is not answering anyway.",
    ),
    CauseKind.BAD_RELEASE: Fix(
        title="Go back to the previous version",
        detail="Undo the latest update to {name}, then repair it calmly.",
        risk="Low. The older version was working.",
    ),
    CauseKind.BAD_CONFIG: Fix(
        title="Restore the previous setting",
        detail="Put back the last working settings for {name}.",
        risk="Low. The older setting was working.",
    ),
    CauseKind.MEMORY_FULL: Fix(
        title="Restart it with more memory",
        detail="Restart {name} with a higher memory limit, then find what fills it.",
        risk="Medium. A few seconds of interruption.",
    ),
    CauseKind.CPU_OVERLOAD: Fix(
        title="Add more helpers",
        detail="Run more copies of {name} to share the work.",
        risk="Low. Costs slightly more while they run.",
    ),
    CauseKind.CONNECTIONS_FULL: Fix(
        title="Free up the lines",
        detail="Close idle connections to {name} and set a sensible limit for each caller.",
        risk="Medium. A few requests may need a retry.",
    ),
    CauseKind.DISK_FULL: Fix(
        title="Add storage space",
        detail="Give {name} more storage and clear old log files.",
        risk="Low. No customer data is removed.",
    ),
    CauseKind.TRAFFIC_SURGE: Fix(
        title="Open more front doors",
        detail="Run more copies of {name} and queue visitors politely until they are ready.",
        risk="Low. Costs slightly more while they run.",
    ),
    CauseKind.PARTNER_OUTAGE: Fix(
        title="Switch to the backup plan",
        detail="Stop waiting on {name}, keep orders safe, and take payment once it recovers.",
        risk="Medium. Some payments will be delayed.",
    ),
    CauseKind.CERTIFICATE_EXPIRED: Fix(
        title="Renew the certificate",
        detail="Issue a new certificate for {name} and turn on automatic renewal.",
        risk="Low. This is a routine task.",
    ),
    CauseKind.NETWORK_FAULT: Fix(
        title="Use a healthy route",
        detail="Move traffic for {name} onto a working network path and retry lost messages.",
        risk="Medium. Brief reconnection.",
    ),
    CauseKind.TEAM_REPORT: Fix(
        title="Talk to the team first",
        detail="Ask the {name} team what they need, and tell the teams that depend on them about the delay.",
        risk="Low. Nothing is changed.",
    ),
    CauseKind.QUEUE_STUCK: Fix(
        title="Move the bad message aside",
        detail="Set the blocking message apart for review and let the rest of {name} continue.",
        risk="Low. Nothing is deleted.",
    ),
}


PREVENT: dict[CauseKind, str] = {
    CauseKind.BAD_RELEASE: "Send each update to a small share of visitors first, and stop it automatically if errors rise.",
    CauseKind.BAD_CONFIG: "Check settings automatically before they go live, and review them like any other change.",
    CauseKind.MEMORY_FULL: "Set an alarm at 80% memory, and look for what keeps growing before the next busy day.",
    CauseKind.CPU_OVERLOAD: "Let {name} add copies of itself when it gets busy, and test it with more visitors than you expect.",
    CauseKind.CONNECTIONS_FULL: "Share connections through a pool, and give every caller a sensible limit.",
    CauseKind.DISK_FULL: "Set an alarm at 80% storage, and delete old logs on a schedule.",
    CauseKind.TRAFFIC_SURGE: "Tell the technical team before big promotions, and practise with a load test.",
    CauseKind.PARTNER_OUTAGE: "Give calls to {name} a short time limit and a backup plan, so their bad day does not become yours.",
    CauseKind.CERTIFICATE_EXPIRED: "Turn on automatic renewal, and set a reminder 30 days before the end date.",
    CauseKind.NETWORK_FAULT: "Retry lost messages automatically, and keep a second network path ready.",
    CauseKind.QUEUE_STUCK: "Move any message that fails several times aside automatically, and set an alarm on queue length.",
    CauseKind.WENT_SILENT: "Restart {name} automatically when it stops, and set an alarm for missing measurements.",
    CauseKind.TEAM_REPORT: "Agree on a quick way for the {name} team to warn others early, and note what would have helped.",
}


def fill(text: str, name: str) -> str:
    return text.format(name=name)


def fix_for(cause: CauseKind, name: str) -> Fix | None:
    fix = FIXES.get(cause)
    return None if fix is None else fix.model_copy(update={"detail": fill(fix.detail, name)})

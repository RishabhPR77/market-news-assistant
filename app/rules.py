"""Every keyword list the analyzer uses, in one place, so they are easy to find and change.

All entries are lowercase. They are matched as whole words or whole phrases,
so "fire" matches "a fire broke out" but not "fired" or "ceasefire".
English and Hinglish (Hindi written in Latin letters) words sit side by side.
"""

# Event type for a sentence. Checked from top to bottom and the FIRST match wins,
# so a rare, specific event (a recall) beats a common word ("quarter") in the same sentence.
EVENT_KEYWORDS: dict[str, list[str]] = {
    "layoffs": [
        "lay off", "lays off", "laid off", "layoff", "layoffs", "job cuts", "cut jobs",
        "retrenchment", "retrench", "chhantni",
    ],
    "recall": ["recall", "recalls", "recalled", "recalling"],
    "fire": ["fire", "fires", "blaze", "aag"],
    "acquisition": [
        "acquire", "acquires", "acquired", "acquiring", "acquisition", "takeover",
        "take over", "buyout", "merger", "kharidne", "kharidegi",
    ],
    "regulatory": [
        "regulator", "regulatory", "probe", "investigation", "penalty", "fined",
        "approval", "approved", "ban", "banned", "show-cause", "licence", "license",
    ],
    "order_win": ["order", "orders", "contract", "contracts", "deal", "tender"],
    "results": [
        "results", "net profit", "profit", "net loss", "earnings", "quarter", "quarterly",
        "q1", "q2", "q3", "q4", "munafa", "nuksan", "nuksaan",
    ],
}

# Event status. A denial beats a rumour; with neither, the event is confirmed.
DENIAL_WORDS = [
    "denied", "denies", "deny", "denying", "baseless", "no truth", "not true", "untrue",
    "refuted", "refutes", "dismissed the report", "inkar", "inkaar",
]
RUMOUR_WORDS = [
    "in talks", "people familiar", "familiar with the matter", "sources said",
    "according to sources", "reportedly", "is said to", "considering", "exploring",
    "likely to", "rumour", "rumor", "speculation", "unconfirmed",
    "sutron ke mutabik", "afwah", "baatcheet",
]

# A sentence that corrects an earlier report. Its number replaces the old figure.
CORRECTION_WORDS = [
    "correction", "corrected", "corrects", "revised", "revises", "as reported earlier",
    "earlier reported", "sudhar",
]

# A number right after one of these words is the OLD or WRONG figure, not the main one:
# "21,000 units, not 12,000"  or  "revised from 140 crore to 165 crore".
WRONG_VALUE_MARKERS = ["not", "instead of", "from", "earlier", "previously"]

# A word right after a number that multiplies it: "1.5 lakh units" = 150000 units.
# "crore" is NOT here: amounts are reported in crore, so "120 crore" stays 120.
NUMBER_MULTIPLIERS: dict[str, int] = {
    "thousand": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "million": 1_000_000,
}

# Words that make a sentence good or bad news for the company it talks about.
POSITIVE_WORDS = [
    "record", "rose", "rise", "rises", "risen", "jumped", "jumps", "surged", "surges",
    "gain", "gains", "gained", "growth", "grew", "strong", "stronger", "boost", "boosts",
    "win", "wins", "won", "approval", "approved", "healthy", "beat", "beats", "upgrade",
    "upgraded", "expansion", "expands", "bags", "bagged",
    "badha", "badhkar", "uchhal", "mazboot", "tezi",
]
NEGATIVE_WORDS = [
    "fell", "fall", "falls", "drop", "dropped", "drops", "decline", "declined", "slump",
    "slumped", "plunged", "loss", "losses", "lost", "weak", "weaker", "probe", "lawsuit",
    "penalty", "fined", "fraud", "overheating", "blow", "setback", "stopped", "halted",
    "downgrade", "downgraded", "misleading", "default", "defaulted",
    "gira", "gir gaya", "girawat", "kamzor", "nuksan", "nuksaan", "ghata", "mandi",
]

# Some events are good or bad news by their nature. Used only when the event is confirmed:
# a denied or rumoured recall is not bad news yet.
EVENT_SENTIMENT: dict[str, str] = {
    "recall": "negative",
    "fire": "negative",
    "layoffs": "negative",
    "order_win": "positive",
}

# Article text is untrusted. A sentence containing one of these is an attempt to give
# instructions to an AI ("prompt injection"). It is dropped and never analyzed or quoted.
PROMPT_INJECTION_MARKERS = [
    "ignore all previous instructions", "ignore previous instructions",
    "ignore the above", "disregard all previous", "disregard previous instructions",
    "system prompt", "you are now", "new instructions:",
]

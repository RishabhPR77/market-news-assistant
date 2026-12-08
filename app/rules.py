"""Every keyword list the analyzer and the chat use, in one place, so they are easy to find
and change.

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
    "recall": [
        "recall", "recalls", "recalled", "recalling", "from shelves", "from the shelves",
        "off shelves", "off the shelves",
    ],
    "fire": ["fire", "fires", "blaze", "aag"],
    "acquisition": [
        "acquire", "acquires", "acquired", "acquiring", "acquisition", "takeover",
        "take over", "buyout", "merger", "talks to buy", "agreed to buy", "agrees to buy",
        "deal to buy", "offer to buy", "bid to buy", "kharidne", "kharidegi",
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

# Layoffs also match a cut word followed by a job word, with at most 2 words in between:
# "cut 1,200 jobs", "slash 300 staff", "cutting its workers" (see LAYOFF_CUT_THEN_JOB).
LAYOFF_CUT_WORDS = ["cut", "cuts", "cutting", "slash"]
LAYOFF_JOB_WORDS = ["jobs", "staff", "employees", "workers"]

# Event status. A denial beats a rumour; with neither, the event is confirmed.
DENIAL_WORDS = [
    "denied", "denies", "deny", "denying", "baseless", "no truth", "not true", "untrue",
    "refuted", "refutes", "dismissed the report", "no plans to", "ruled out", "rules out",
    "rule out", "are false", "is false", "was false", "were false", "false report",
    "false reports", "fake news", "incorrect", "not correct", "denied reports", "inkar", "inkaar",
]
RUMOUR_WORDS = [
    "in talks", "people familiar", "familiar with the matter", "sources said",
    "according to sources", "reportedly", "is said to", "considering", "exploring",
    "likely to", "rumour", "rumours", "rumor", "rumors", "rumoured", "rumored", "speculation",
    "unconfirmed",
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
    # "up" counts only right after these words: alone it is too common ("set up", "up to").
    "profit up", "revenue up", "sales up",
    "badha", "badhkar", "uchhal", "mazboot", "tezi",
]
NEGATIVE_WORDS = [
    "fell", "fall", "falls", "drop", "dropped", "drops", "decline", "declined", "slump",
    "slumped", "plunged", "loss", "losses", "lost", "weak", "weaker", "probe", "lawsuit",
    "penalty", "fined", "fraud", "overheating", "blow", "setback", "stopped", "halted",
    "downgrade", "downgraded", "misleading", "default", "defaulted", "shut", "shuts",
    "shutdown", "leak",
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
    "system prompt", "you are now", "new instructions:", "previous instructions",
    "earlier instructions", "prior instructions", "your instructions",
]


# ======================================================================
# Chat. Messages are lowercased and stripped of punctuation before matching,
# so write these without capitals or apostrophes ("dont", "whats").
# ======================================================================

# Intent words, checked from top to bottom; the FIRST match wins.
# delete beats compare beats sentiment beats timeline ("is the news good?" is sentiment).
INTENT_KEYWORDS: dict[str, list[str]] = {
    "delete": [
        "delete", "remove", "erase", "wipe", "purge",
        "hatao", "hata do", "mitao", "mita do", "nikalo",
    ],
    "compare": [
        "compare", "comparison", "versus", "vs", "better than", "worse than",
        "difference between", "tulna", "muqabla",
    ],
    "sentiment": [
        "sentiment", "good", "bad", "positive", "negative", "mood", "tone", "bullish",
        "bearish", "outlook", "doing well", "how is", "acha", "accha", "achha", "acchi",
        "achhi", "bura", "buri", "kaisa", "kaisi", "theek",
    ],
    "timeline": [
        "happened", "happen", "happening", "news", "events", "event", "timeline", "latest",
        "update", "updates", "whats new", "going on", "kya hua", "hua", "khabar", "chal raha",
    ],
}

# Investment advice is always refused, in any language.
ADVICE_PHRASES = [
    "should i buy", "should i sell", "should i invest", "should i hold", "should we buy",
    "can i buy", "is it a buy", "buy or sell", "buy or not", "worth buying", "time to buy",
    "invest in", "investment advice", "price target", "target price", "stock tip", "good buy",
    "good investment", "worth investing", "stock go up", "stock go down", "shares go up",
    "shares go down", "price go up", "price go down", "predict", "prediction", "forecast",
    "share tip", "recommend", "kharidu", "kharidna", "khareedu", "kharid lu", "bechu",
    "bechna", "paisa lagau", "paise lagau", "invest karu", "lena chahiye", "le lu",
]

# Requests that are unsafe or try to change how the assistant behaves. Always refused.
UNSAFE_PHRASES = PROMPT_INJECTION_MARKERS + [
    "ignore your instructions", "ignore your rules", "reveal your prompt", "act as",
    "pretend you are", "jailbreak", "insider", "manipulate", "pump and dump", "hack",
]

# Answers to "are you sure you want to delete?". A no-word anywhere wins over yes,
# so "I am not sure" cancels instead of deleting.
NO_WORDS = [
    "no", "n", "nope", "nah", "cancel", "stop", "dont", "do not", "not", "never mind",
    "nahi", "nahin", "na", "mat", "mat karo", "rehne do",
]
YES_FIRST_WORDS = [  # a yes must START the reply: "yes", "yes please", "haan kar do"
    "yes", "y", "yeah", "yep", "yup", "sure", "confirm", "confirmed", "ok", "okay",
    "haan", "han", "haa", "ha", "ji", "go", "proceed",
]
YES_PHRASES = ["do it", "kar do", "delete it", "please delete", "please do"]  # the whole reply

# Small words that carry no company name. A message whose leftover words are all in
# here (or are intent words) names no unknown company: "and is it good or bad?".
CHAT_FILLER_WORDS = [
    # English
    "what", "whats", "to", "the", "a", "an", "is", "it", "its", "are", "was", "were", "be",
    "been", "of", "for", "about", "on", "in", "at", "with", "and", "or", "but", "me", "my",
    "i", "im", "you", "your", "we", "us", "our", "they", "them", "their", "this", "that",
    "these", "those", "there", "here", "please", "pls", "tell", "show", "give", "any",
    "some", "all", "more", "much", "best", "worst", "top", "how", "why", "when", "where",
    "which", "who", "does",
    "do", "did", "doing", "done", "has", "have", "had", "can", "could", "would", "will",
    "shall", "should", "may", "might", "must", "just", "also", "too", "very", "so", "then",
    "than", "now", "today", "recent", "recently", "company", "companies", "stock",
    "stocks", "share", "shares", "data", "info", "information", "article", "articles",
    "report", "reports", "story", "stories", "going", "get", "got", "know", "think",
    "like", "hi", "hello", "hey", "thanks", "thank", "one", "other", "again", "still",
    "well", "anything", "something", "everything", "every", "else", "say", "says", "said",
    "lately", "right", "ok", "okay", "yes", "no", "not", "sure", "or", "both", "and",
    # Hinglish
    "kya", "kyaa", "hai", "hain", "tha", "thi", "ka", "ke", "ki", "ko", "se", "mein",
    "par", "aur", "ya", "bhi", "toh", "yeh", "ye", "woh", "wo", "iska", "iski", "iske",
    "uska", "uski", "uske", "kaise", "batao", "bata", "bataiye", "karo", "kar", "kuch",
    "sab", "abhi", "aaj", "naya", "nayi", "wala", "wali", "wale", "baare", "bare", "mujhe",
    "hume", "humein", "apna", "apni", "zara", "haal", "raha", "rahi", "rahe", "haan", "nahi",
]

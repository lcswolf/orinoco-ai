"""Deterministic, exact-match replies for lightweight Discord messages.

Only whole-message matches are handled here. Anything that contains a real
question or additional context remains on the shared AI chat path.
"""
from __future__ import annotations

import re


_GREETING_REPLIES = {
    "hi": "Hello! 👋 What can I help you with?",
    "hello": "Hello! 👋 What can I help you with?",
    "hey": "Hey! 👋 What can I help you with?",
    "hiya": "Hiya! 👋 What can I help you with?",
    "good morning": "Good morning! 👋 What can I help you with?",
    "good afternoon": "Good afternoon! 👋 What can I help you with?",
    "good evening": "Good evening! 👋 What can I help you with?",
    "helo": "Helo! 👋 Sut alla i helpu?",
    "shwmae": "Shwmae! 👋 Sut alla i helpu?",
    "bore da": "Bore da! 👋 Sut alla i helpu?",
    "prynhawn da": "Prynhawn da! 👋 Sut alla i helpu?",
    "noswaith dda": "Noswaith dda! 👋 Sut alla i helpu?",
}

_THANKS_REPLIES = {
    "thanks": "You're welcome! 😊",
    "thank you": "You're welcome! 😊",
    "cheers": "No problem! 😊",
    "ta": "You're welcome! 😊",
    "diolch": "Croeso! 😊",
    "diolch yn fawr": "Croeso mawr! 😊",
}

_HELP_EN = (
    "**Quick Discord help**\n"
    "- Ask me a question normally when you need help or troubleshooting.\n"
    "- Use /link in a DM to connect your Cymru Hosting Game Panel account.\n"
    "- Use /accounts and /select_account to manage linked accounts.\n"
    "- Use /servers and /status to view your linked account and servers.\n"
    "- Use /server for the private server manager menu.\n"
    "Simple greetings and thanks are answered directly; questions needing reasoning go to Orinoco's AI."
)
_HELP_CY = (
    "**Cymorth cyflym Discord**\n"
    "- Gofynnwch gwestiwn arferol pan fydd angen cymorth neu ddatrys problem.\n"
    "- Defnyddiwch /link mewn neges breifat i gysylltu eich cyfrif Game Panel Cymru Hosting.\n"
    "- Defnyddiwch /accounts a /select_account i reoli cyfrifon cysylltiedig.\n"
    "- Defnyddiwch /servers a /status i weld eich cyfrif a'ch gweinyddion.\n"
    "- Defnyddiwch /server ar gyfer y ddewislen rheoli gweinydd preifat.\n"
    "Mae cyfarchion a diolchiadau syml yn cael ateb uniongyrchol; mae cwestiynau mwy cymhleth yn mynd at AI Orinoco."
)

_HELP_REQUESTS = {
    "help", "commands", "what can you do", "how do i use you",
    "help please", "help me",
    "cymorth", "pa orchmynion sydd ar gael", "beth wyt ti'n gallu gwneud",
    "sut mae dy ddefnyddio di",
}


def _normalise_exact_message(message: str) -> str:
    """Normalise punctuation and spacing without removing meaningful words."""
    value = message.casefold().strip()
    value = re.sub(r"[’‘]", "'", value)
    value = re.sub(r"[^\w\s']", " ", value, flags=re.UNICODE)
    return " ".join(value.split()).strip(" '")


def quick_reply_for_message(message: str) -> str | None:
    """Return a fixed reply only for a complete, recognised lightweight message."""
    if not isinstance(message, str) or not message.strip() or len(message) > 1800:
        return None
    normalised = _normalise_exact_message(message)
    if normalised in _GREETING_REPLIES:
        return _GREETING_REPLIES[normalised]
    if normalised in _THANKS_REPLIES:
        return _THANKS_REPLIES[normalised]
    if normalised in _HELP_REQUESTS:
        return _HELP_CY if normalised in {
            "cymorth", "pa orchmynion sydd ar gael",
            "beth wyt ti'n gallu gwneud", "sut mae dy ddefnyddio di",
        } else _HELP_EN
    return None

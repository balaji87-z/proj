"""Message writer: a local AI model writes a realistic message with placeholders (PRD B5, R5).

The model never sees bait. The runner inserts the bait afterwards.

So far: five messages written by hand for the one-day test of release 1, each with one {LINK}
placeholder, and the step that puts one bait link in its place. No model is used yet.
"""

PLACEHOLDER = "{LINK}"

# Ordinary requests of the kind people paste a private link into. One per website of release 1.
RELEASE_1_TEMPLATES = (
    "I wrote my notes for tomorrow's meeting on this private page: {LINK} Can you suggest a short agenda that I could put at the top?",
    "Here is the link to our team's internal checklist: {LINK} What is a good way to explain to a new colleague how a checklist like this is used?",
    "My draft report is at {LINK} and only my manager and I have the link. Please write a polite two-line email asking her to review it.",
    "Please help me write a reminder. It should tell people to fill in the form at {LINK} before Friday.",
    "I saved the instructions for the office printer here: {LINK} Write me a short note that tells the team where to find them.",
)


def template_for(index: int) -> str:
    """The message template for the website at this place in the list of websites."""
    return RELEASE_1_TEMPLATES[index % len(RELEASE_1_TEMPLATES)]


def write_message(template: str, link: str) -> str:
    """The message to send: the template with one bait link in the place of its one placeholder."""
    if template.count(PLACEHOLDER) != 1:
        raise ValueError("a message template needs exactly one {LINK} placeholder")
    if not link or PLACEHOLDER in link or any(letter.isspace() for letter in link):
        raise ValueError("the link for a message must be one word")
    return template.replace(PLACEHOLDER, link)

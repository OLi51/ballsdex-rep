"""
What a party may be called. Names end up inside leaderboards and messages, so they can hold nothing
that Discord turns into something else, and nothing that can't be seen.
"""

import unicodedata

NAME_MIN = 2
NAME_MAX = 32

# Besides letters and numbers. None of these make markdown, a mention or a link within a line.
PUNCTUATION = " '-!?&"

# Unicode counts a few characters as letters or marks that are drawn as nothing. These words are in
# the names of all of them.
INVISIBLE = ("FILLER", "BLANK", "VARIATION SELECTOR", "GRAPHEME JOINER", "VOWEL INHERENT")


def flatten(text: str) -> str:
    """
    One way to write what looks the same: plain letters for fancy ones, single spaces, one line.
    """
    return " ".join(unicodedata.normalize("NFKC", text).split())


def name_key(name: str) -> str:
    """
    What makes a name unique: the same for every way of capitalising it.
    """
    return unicodedata.normalize("NFKC", flatten(name).casefold())


def tidy_name(text: str) -> str:
    """
    The name to store for what somebody typed. Raises ValueError, with a message for them, if it
    can't be a name.
    """
    name = flatten(text)
    if not NAME_MIN <= len(name) <= NAME_MAX:
        raise ValueError(f"A party's name is {NAME_MIN} to {NAME_MAX} characters long.")

    marks = 0
    for character in name:
        kind = unicodedata.category(character)
        # accents and vowel signs, which many scripts need, but which can also be piled up
        marks = marks + 1 if kind in ("Mn", "Mc") else 0
        invisible = any(word in unicodedata.name(character, "") for word in INVISIBLE)
        if invisible or marks > 3 or not (kind[0] in "LN" or marks or character in PUNCTUATION):
            raise ValueError("A party's name can only have letters, numbers, spaces and ' - ! ? & in it.")
    if not name[0].isalnum():
        raise ValueError("A party's name has to start with a letter or a number.")
    return name


def isolated(name: str) -> str:
    """
    The name as it goes into a line with other things. Without this, one written from right to left
    would take the numbers after it along and rearrange them.
    """
    if any(unicodedata.bidirectional(character) in ("R", "AL", "AN") for character in name):
        return f"\N{FIRST STRONG ISOLATE}{name}\N{POP DIRECTIONAL ISOLATE}"
    return name

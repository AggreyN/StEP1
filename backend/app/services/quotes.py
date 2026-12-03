"""The one real quote in each weekly digest.

Ten, hand-checked against a real speech, book or published letter — never
generated, and never taken from an online "quotes" list, which is exactly
where misattribution comes from. The source is kept next to each one so it
can be checked again later.

Same quote for every recipient in a given week (the point is "this week's
quote", not a random one per person), chosen by ISO week number so it is
stable without storing anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Quote:
    text: str
    author: str


QUOTES: tuple[Quote, ...] = (
    # Stanford commencement address, 2005.
    Quote("The only way to do great work is to love what you do.", "Steve Jobs"),
    # "Letter to My Daughter", 2008.
    Quote("You may encounter many defeats, but you must not be defeated.", "Maya Angelou"),
    # "Citizenship in a Republic", address at the Sorbonne, Paris, 1910.
    Quote(
        "It is hard to fail, but it is worse never to have tried to succeed.",
        "Theodore Roosevelt",
    ),
    # Widely published in her own essays and interviews.
    Quote("You must do the things you think you cannot do.", "Eleanor Roosevelt"),
    # From her essays.
    Quote("Alone we can do so little; together we can do so much.", "Helen Keller"),
    # From her memoir, published posthumously by her daughter Eve Curie.
    Quote("Nothing in life is to be feared, it is only to be understood.", "Marie Curie"),
    # Commencement address, Barnard College, 1979.
    Quote("If you surrender to the wind, you can ride it.", "Toni Morrison"),
    # Widely documented saying from her career and interviews.
    Quote("If they don't give you a seat at the table, bring a folding chair.", "Shirley Chisholm"),
    # "My Beloved World", 2013.
    Quote("You cannot value dreams according to the odds of their coming true.", "Sonia Sotomayor"),
    # "The Left Hand of Darkness", 1969.
    Quote(
        "It is good to have an end to journey toward; but it is the journey "
        "that matters, in the end.",
        "Ursula K. Le Guin",
    ),
)


def quote_of_the_week(today: date | None = None) -> Quote:
    today = today or date.today()
    return QUOTES[today.isocalendar().week % len(QUOTES)]

"""Create a local mail draft; never contact a mail server."""

import re
from urllib.parse import quote

from PySide6 import QtCore

from nightygo.sgf import SgfCollection, serialize_sgf


def draft_url(address: str, collection: SgfCollection, subject: str) -> QtCore.QUrl:
    """Use the same conservative encoded mailto limit as the web client."""
    address = address.strip()
    if not re.fullmatch(r"[^\s@,;:?&#%/<>]+@[^\s@,;:?&#%/<>]+", address):
        raise ValueError("Enter one email address.")
    url = (f"mailto:{quote(address, safe='@')}?subject={quote(subject, safe='')}"
           f"&body={quote(serialize_sgf(collection), safe='')}")
    if len(url) > 7000:
        raise ValueError("This game is too large for email. Export the SGF and attach it instead.")
    return QtCore.QUrl.fromEncoded(url.encode("ascii"))

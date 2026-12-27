"""
The text of the server's log, without email addresses.

The code names an account by its number (user.pk). What the code did not write can still bring
an address: a mail server names the recipient that it refuses, PostgreSQL names the value that
was already there, and people type what they want in a title or a search. The formatters of
LOGGING (core/settings.py) put a placeholder in its place and leave the rest as it was.
"""
import logging
import re

# The same one as in intake/privacy.py.
PLACEHOLDER = '[correo]'

# What an address is made of, without the marks that surround it in an exception, a path or a
# JSON: {'ana@example.com': (550, ...)}, (email)=(ana@example.com), /api/ana@example.com/
_CHAR = r'''[^\s@'"`<>()\[\]{}=,;:/?&|\\]'''

# An address starts where a run of those characters starts. Trying from the middle of the run
# too would be wasted, and slow: a request writes its path in the log, and a path can be long.
# Right before the @ any character is good, because an address can end its name with a mark.
_ADDRESS = re.compile(rf'(?<!{_CHAR}){_CHAR}*[^\s@]@\[?{_CHAR}+')


def without_emails(text):
    return _ADDRESS.sub(PLACEHOLDER, text)


class EmailFreeFormatter(logging.Formatter):
    """The usual formatter, with every address covered, also inside a traceback."""

    def format(self, record):
        return without_emails(super().format(record))

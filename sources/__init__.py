"""Shared HTTP client for the newspaper sources.

Both sources sit behind CDNs that fingerprint the TLS/HTTP2 handshake, so a
stock requests/urllib3 client gets its stream reset before it sees a response.
primp impersonates a real browser's fingerprint, which is why it is preferred
here and plain requests is only a fallback.

The profile is pinned in one place because primp does NOT raise on an unknown
one: it prints "Impersonate 'x' does not exist, using 'random'" to stderr and
silently falls back to a random fingerprint. A stale pin therefore degrades
into intermittent, hard-to-attribute fetch failures rather than an error at
startup. primp 1.3.1 dropped chrome_130, which is exactly how that happened.
"""

import contextlib
import io

# Must be a profile the installed primp actually ships; primp 1.3.1 knows
# chrome_144 and up, and nothing older. Verify after bumping primp -- see the
# module docstring for why a wrong value fails quietly.
#
# Check one candidate per process, because primp emits the fallback warning
# only once per interpreter and a loop will make every profile after the first
# look valid:
#   python3 -c 'import primp; primp.Client(impersonate="chrome_146")'
IMPERSONATE = 'chrome_146'

_FALLBACK_WARNING = 'does not exist'


def make_client():
    """Return an HTTP client, impersonating a browser when primp is available."""
    try:
        import primp
    except ImportError:
        print("Warning: primp not installed, using requests")
        import requests
        return requests

    # primp reports an unusable profile on stderr instead of raising, so catch
    # that here rather than letting it surface days later as a CDN block.
    captured = io.StringIO()
    with contextlib.redirect_stderr(captured):
        client = primp.Client(impersonate=IMPERSONATE)

    warning = captured.getvalue()
    if _FALLBACK_WARNING in warning:
        print(
            "Warning: primp rejected impersonate=%r and fell back to a random "
            "fingerprint; requests may be blocked. Update IMPERSONATE in "
            "sources/__init__.py to a profile this primp supports. (%s)"
            % (IMPERSONATE, warning.strip())
        )
    elif warning:
        print(warning, end='')

    return client

#!/usr/bin/env python3
"""
pcsc_ctx.py - PC/SC access that survives a restart of the host's pcscd, and the PIN rejections
all card clients of this engine share.

pyscard keeps ONE process-wide context (PCSCContext) and lists readers through it. A context
belongs to the daemon instance that issued it, so after pcscd restarts every call on it fails for
good. pyscard 2.0.5 re-creates it only on SCARD_E_SERVICE_STOPPED (Windows); pcsc-lite answers
SCARD_E_NO_SERVICE, so a long-lived process kept failing until it was restarted, although a fresh
context would have worked. Card connections own a separate context each: opening a new one is
enough there, but a HELD one is dead and has to be noticed (connection_lost).

Shared by pin_keeper.py, ami_usim.py and swu_ike.py. Nothing here sends an APDU, so renewing a
context can never cost a PIN try; callers re-run their ICCID / tries-left checks on reconnect.

PIN rejections: each client VERIFYs the same configured PIN on its own, so a PIN the card refused
for one of them must not be sent by another. $VOWIFI_RUNDIR/pin_rejected.<iccid> records the tries
counter after the refusal and the status word. It blocks every further VERIFY on that card until
the counter goes up (someone entered a correct PIN). Check and record inside the card transaction
that does the VERIFY. The entrypoint clears the records: a new engine run may have a new PIN.
"""
from __future__ import annotations

import glob
import os

from smartcard.Exceptions import CardServiceStoppedException
from smartcard.System import readers as _pyscard_readers
from smartcard.pcsc.PCSCContext import PCSCContext
from smartcard.scard import SCardStatus

RUNDIR = os.environ.get("VOWIFI_RUNDIR", "/run/vowifi")
_UNKNOWN = "unknown"  # record key of a card whose ICCID could not be read
_rejected = {}        # this process's copy, so a failed file write can't lead to a resend

# The daemon (or our session with it) is gone, as opposed to a reader or card problem.
SERVICE_LOST = frozenset((
    0x80100003,  # SCARD_E_INVALID_HANDLE
    0x80100013,  # SCARD_F_COMM_ERROR
    0x8010001D,  # SCARD_E_NO_SERVICE
    0x8010001E,  # SCARD_E_SERVICE_STOPPED
))


def _lost(hresult) -> bool:
    # pyscard returns these codes sign-extended on some builds.
    return isinstance(hresult, int) and (hresult & 0xFFFFFFFF) in SERVICE_LOST


def is_service_lost(exc) -> bool:
    return isinstance(exc, CardServiceStoppedException) or _lost(getattr(exc, "hresult", None))


def readers():
    """smartcard.System.readers(), with the cached context renewed once if it went stale.
    Raises as before while the daemon is really down; the next call tries again."""
    try:
        return _pyscard_readers()
    except Exception as e:  # noqa
        if not is_service_lost(e):
            raise
        print(f"[pcsc] context lost ({e}); renewing", flush=True)
    PCSCContext.renewContext()
    return _pyscard_readers()


def hcard_of(conn):
    """The raw SCARDHANDLE under pyscard's connection decorators, or None."""
    obj = conn
    for _ in range(5):
        if hasattr(obj, "hcard"):
            return obj.hcard
        obj = getattr(obj, "component", None)
        if obj is None:
            break
    return None


def connection_lost(conn) -> bool:
    """True if a held connection died with its daemon. SCardStatus sends no APDU, so the card's
    selected file and PIN state are untouched. Card-level results (reset, removed, shared) are
    not our business here and count as alive."""
    hcard = hcard_of(conn)
    return hcard is not None and _lost(SCardStatus(hcard)[0])


def _record_path(key) -> str:
    return os.path.join(RUNDIR, "pin_rejected." + key)


def _records() -> dict:
    """{iccid or "unknown": (tries_left, sw)}"""
    out = dict(_rejected)
    for path in glob.glob(_record_path("*")):
        try:
            with open(path) as f:
                tries, sw = f.read().split()
            out[path.rsplit(".", 1)[1]] = (int(tries), sw)
        except (OSError, ValueError):
            continue  # cleared meanwhile, or a temp file
    return out


def pin_refused(iccid, tries):
    """Status word of an earlier refusal that forbids sending the PIN to this card now, or None.
    An unreadable ICCID, on either side, counts as the same card; so does an unknown counter."""
    key = iccid or _UNKNOWN
    for rec, (left, sw) in _records().items():
        if (_UNKNOWN in (key, rec) or rec == key) and (tries is None or tries <= left):
            return sw
    return None


def note_verify(iccid, tries, sw1, sw2) -> None:
    """Record the outcome of a VERIFY. `tries` is the counter before it, or None."""
    key = iccid or _UNKNOWN
    if (sw1, sw2) == (0x90, 0x00):
        _rejected.pop(key, None)     # other cards' records stay
        try:
            os.unlink(_record_path(key))
        except OSError:
            pass
        return
    left = sw2 & 0x0F if sw1 == 0x63 else (tries or 0)
    sw = f"{sw1:02x}{sw2:02x}"
    _rejected[key] = (left, sw)
    tmp = _record_path(key) + f".tmp{os.getpid()}"
    try:
        with open(tmp, "w") as f:
            f.write(f"{left} {sw}")
        os.replace(tmp, _record_path(key))
    except OSError as e:
        print(f"[pcsc] cannot record the PIN rejection: {e}", flush=True)

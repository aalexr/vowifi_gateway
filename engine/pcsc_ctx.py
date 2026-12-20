#!/usr/bin/env python3
"""
pcsc_ctx.py - PC/SC access that survives a restart of the host's pcscd.

pyscard keeps ONE process-wide context (PCSCContext) and lists readers through it. A context
belongs to the daemon instance that issued it, so after pcscd restarts every call on it fails for
good. pyscard 2.0.5 re-creates it only on SCARD_E_SERVICE_STOPPED (Windows); pcsc-lite answers
SCARD_E_NO_SERVICE, so a long-lived process kept failing until it was restarted, although a fresh
context would have worked. Card connections own a separate context each: opening a new one is
enough there, but a HELD one is dead and has to be noticed (connection_lost).

Shared by pin_keeper.py, ami_usim.py and swu_ike.py. Nothing here sends an APDU, so renewing a
context can never cost a PIN try; callers re-run their ICCID / tries-left checks on reconnect.
"""
from __future__ import annotations

from smartcard.Exceptions import CardServiceStoppedException
from smartcard.System import readers as _pyscard_readers
from smartcard.pcsc.PCSCContext import PCSCContext
from smartcard.scard import SCardStatus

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

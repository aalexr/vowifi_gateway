#!/usr/bin/env python3
"""
healthcheck.py - Container health probe (HEALTHCHECK in the Containerfile).

Healthy (exit 0) means the line can work: SIM usable, SWu tunnel CONNECTED, Asterisk answering
and registered to the IMS. Anything else exits 1. One line saying why goes to stdout, which
Podman keeps in the container's health log (`podman inspect`).

Read-only by design: it looks at the status files in $VOWIFI_RUNDIR and asks Asterisk over its
CLI socket. It never opens the card (no APDUs, no PIN verification) and nothing restarts the
container on "unhealthy": recovery stays with the entrypoint supervisor and the manager.

The SIM is checked even while the line is still registered: without the reader the next
re-REGISTER or tunnel re-authentication fails.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

RUNDIR = os.environ.get("VOWIFI_RUNDIR", "/run/vowifi")
CLI_TIMEOUT = 5  # seconds per Asterisk command; two of them fit in HEALTHCHECK --timeout
PIN_OK = ("VERIFIED", "PIN_DISABLED")


class Unhealthy(Exception):
    pass


def read_status(name: str) -> dict:
    try:
        with open(os.path.join(RUNDIR, name)) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def asterisk(command: str) -> str:
    try:
        res = subprocess.run(["asterisk", "-rx", command], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace",
                             timeout=CLI_TIMEOUT)
    except subprocess.TimeoutExpired:
        raise Unhealthy("Asterisk is not answering") from None
    except OSError as e:
        raise Unhealthy(f"cannot run asterisk: {e}") from None
    if res.returncode != 0:
        raise Unhealthy("Asterisk is not running")
    return res.stdout


def check() -> None:
    pin = read_status("pin_status.json").get("state") or "unknown"
    if pin not in PIN_OK:
        raise Unhealthy(f"SIM not usable: {pin}")

    swu = read_status("swu_status.json")
    if swu.get("state") != "CONNECTED":
        why = swu.get("ike_reason") or swu.get("reason_code")
        raise Unhealthy(f"tunnel {swu.get('state') or 'not started'}" + (f" ({why})" if why else ""))

    m = re.search(r"^\s*volte_ims/\S+\s+\S+\s+(\w+)", asterisk("pjsip show registrations"), re.M)
    reg = m.group(1) if m else "unknown"
    if reg != "Registered":
        raise Unhealthy(f"IMS registration: {reg}")
    # Asterisk keeps "Registered" after the network removed the registration; the reg-event
    # state in astdb is authoritative (same rule as control/src/status.rs). No key = no event yet.
    m = re.search(r"^Value:\s*(terminated\S*)", asterisk("database get volte reginfo"), re.M)
    if m:
        raise Unhealthy(f"IMS registration removed by the network: {m.group(1)}")


def main() -> int:
    try:
        check()
    except Unhealthy as e:
        print(e)
        return 1
    print("registered")
    return 0


if __name__ == "__main__":
    sys.exit(main())

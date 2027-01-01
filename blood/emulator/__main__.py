"""python3 -I blood/emulator [PORT [KLMS_ORIGIN SSO_ORIGIN]]: prints the origin, then serves until killed.

The two origins are for a front such as tls_check.py that gives each service its own address."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import site_pages
import sso
import wire

state = wire.State()
server = wire.serve(int(sys.argv[1]) if len(sys.argv) > 1 else 0, [sso.handle, site_pages.handle], state)
print(state.origin, flush=True)
if len(sys.argv) > 2:
    state.origin, state.sso_origin = sys.argv[2:]
server.serve_forever()

"""python3 -I blood/emulator [PORT]: prints the origin, then serves until killed."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import site_pages
import sso
import wire

state = wire.State()
server = wire.serve(int(sys.argv[1]) if len(sys.argv) > 1 else 0, [sso.handle, site_pages.handle], state)
print(state.origin, flush=True)
server.serve_forever()

"""PyInstaller entry point.

PyInstaller runs its entry script as a top-level module called __main__, with
no parent package. framework_system_tool/__main__.py uses relative imports, so
pointing PyInstaller straight at it produced an exe that died on every launch
with "attempted relative import with no known parent package". This file
imports the package properly and hands over.
"""

from framework_system_tool.__main__ import main

raise SystemExit(main())

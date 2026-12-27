#!/usr/bin/env python
"""Source entry for ArrayReader (PyInstaller uses this file)."""
import os
import sys

if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from arrayreader.app import main
    raise SystemExit(main())

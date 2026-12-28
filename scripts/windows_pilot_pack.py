"""PyInstaller entry point for the private portable synthetic edition."""
from scripts.mobile_pilot_entry import main

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        # A real console interruption also unwinds the worker's resource contexts.
        raise SystemExit(0)

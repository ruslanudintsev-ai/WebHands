"""Allow `python -m webhands`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())

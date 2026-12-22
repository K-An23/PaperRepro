"""Start the existing web backend with a persistent log on Windows."""

import ctypes
from datetime import datetime
from pathlib import Path
import sys
import traceback


def main():
    port = int(sys.argv[1])
    log_path = Path(sys.argv[2])
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with log_path.open("a", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            attached = bool(ctypes.windll.kernel32.GetConsoleWindow())
            print(f"\n{datetime.now().isoformat(timespec='seconds')} starting PaperRepro on {port}; console attached: {attached}")
            import uvicorn
            from paper_repro.server import create_app
            uvicorn.run(create_app(), host="127.0.0.1", port=port)
        except Exception:
            traceback.print_exc()
            return 1
        finally:
            sys.stdout, sys.stderr = sys.__stdout__, sys.__stderr__
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

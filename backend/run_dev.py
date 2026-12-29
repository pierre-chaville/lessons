"""
Development server startup script for Windows network drives.
This script works around multiprocessing issues on network drives.

Use --no-reload for a faster startup without multiprocessing (restart manually after each change).
"""
import argparse
import multiprocessing
import sys

# Force multiprocessing to use 'spawn' method explicitly for Windows
if sys.platform == 'win32':
    multiprocessing.set_start_method('spawn', force=True)

if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the API locally")
    parser.add_argument("--no-reload", action="store_true", help="do not restart when the code changes")
    args = parser.parse_args()

    # Run uvicorn with settings optimized for network drives
    uvicorn.run(
        "app.main:app",
        host="127.0.0.1",
        port=10000,
        reload=not args.no_reload,
        reload_delay=0.5,  # Add slight delay to avoid rapid reloads
        log_level="info"
    )

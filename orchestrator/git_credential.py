#!/usr/bin/env python3
"""Supply the factory token to Git for HTTPS github.com requests only."""

import os
import sys


def main() -> int:
    # Git may request storage or erasure; this helper never stores credentials.
    if len(sys.argv) != 2 or sys.argv[1] != "get":
        return 0
    fields = {}
    for line in sys.stdin:
        line = line.rstrip("\n")
        if not line:
            break
        key, separator, value = line.partition("=")
        if separator:
            fields[key] = value
    if fields.get("protocol") != "https" or fields.get("host", "").lower() not in {
        "github.com", "github.com:443",
    }:
        return 0
    token = os.getenv("GITHUB_TOKEN", "")
    if not token or "\n" in token or "\r" in token:
        return 0
    print("username=x-access-token")
    print(f"password={token}")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Authored transport for a real collector CLI child; no DB/CAS acceptance substitution."""

import argparse
import json
import os
import select
import sys
from pathlib import Path

import httpcore

import osint_workbench
from osint_workbench import cli, feed_parser, fetch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", type=Path)
    parser.add_argument("raw", type=Path)
    parser.add_argument("observation", type=Path)
    parser.add_argument("--entered", type=int)
    parser.add_argument("--release", type=int)
    args = parser.parse_args()
    body = args.raw.read_bytes()
    observation = {
        "pid": os.getpid(),
        "origin": osint_workbench.__file__,
        "parser_origin": feed_parser.__file__,
        "backend_calls": 0,
        "requests": 0,
    }

    class Wire:
        def __init__(self):
            self.request = bytearray()
            self.response = b""
            self.replied = False

        def write(self, data, timeout=None):
            self.request.extend(data)
            assert len(self.request) <= 8192
            if b"\r\n\r\n" in self.request and not self.replied:
                assert self.request.startswith(b"GET /feed HTTP/1.1\r\n")
                assert b"\r\nHost: replay.fixture.invalid\r\n" in self.request
                observation["requests"] += 1
                self.replied = True
                self.response = (
                    b"HTTP/1.1 200 OK\r\nContent-Type: application/rss+xml\r\n"
                    + b"Content-Length: "
                    + str(len(body)).encode()
                    + b"\r\nConnection: close\r\n\r\n"
                    + body
                )

        def read(self, maximum, timeout=None):
            data, self.response = self.response[:maximum], self.response[maximum:]
            return data

        def close(self):
            pass

        def get_extra_info(self, name):
            return None

    class Backend(httpcore.SyncBackend):
        def connect_tcp(self, host, port, **kwargs):
            assert host == "replay.fixture.invalid" and port == 80
            observation["backend_calls"] += 1
            if args.entered is not None:
                os.write(args.entered, b"r")
                assert select.select([args.release], [], [], 10)[0], "fixture barrier expired"
                assert os.read(args.release, 1) == b"g"
            return Wire()

    # Only the network boundary is authored. The CLI still validates its real
    # collector login and invokes the real collector, parser child, DB and CAS.
    fetch._PublicBackend = lambda deadline: Backend()
    sys.argv = ["osint-workbench", "collect", "--config", str(args.config)]
    try:
        cli.main()
    finally:
        args.observation.write_text(json.dumps(observation))


if __name__ == "__main__":
    main()

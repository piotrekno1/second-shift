"""OpenSSH ProxyCommand for Namespace's managed SSH service over WSS."""

import os
import re
import sys
import threading

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import ClientConnection, connect

INGRESS_TOKEN = "SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN"


def valid_endpoint(endpoint: str, instance: str) -> bool:
    # Only send the runner's ingress credential to Namespace gateways.
    return instance.isalnum() and bool(
        re.fullmatch(
            r"wss://gate\.[a-z0-9-]+\.nscluster\.cloud(?::443)?/"
            + re.escape(instance)
            + "/22",
            endpoint,
        )
    )


def send_input(connection: ClientConnection) -> None:
    try:
        while data := os.read(0, 65536):
            connection.send(data)
    except ConnectionClosed:
        return
    finally:
        connection.close()


def main() -> None:
    instance, endpoint = sys.argv[1:]
    if not valid_endpoint(endpoint, instance):
        sys.exit("Invalid Namespace SSH service endpoint.")
    with connect(
        endpoint,
        additional_headers={
            "x-nsc-ingress-auth": "Bearer " + os.environ[INGRESS_TOKEN]
        },
        proxy=None,
        compression=None,
        open_timeout=10,
        close_timeout=1,
    ) as connection:
        threading.Thread(target=send_input, args=(connection,), daemon=True).start()
        for data in connection:
            if not isinstance(data, bytes):
                sys.exit("Expected a binary Namespace SSH frame.")
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()

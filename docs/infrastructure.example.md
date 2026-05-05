# Infrastructure Template

This file is a sanitized template for local infrastructure notes.

Copy it to `docs/infrastructure.md` for local use. Do not commit the local
file if it contains private network topology, hostnames, IP addresses, SSH
aliases, credentials, deployment paths, or service inventory.

## Hosts

| Name | Role | Address | Notes |
| --- | --- | --- | --- |
| example-host | Example role | 192.0.2.10 | Replace locally |

## Services

| Service | Host | Port | Data Path | Notes |
| --- | --- | --- | --- | --- |
| example-service | example-host | 0000 | `/path/to/data` | Replace locally |

## Operations

- Keep real runbooks and credentials outside Git.
- Prefer environment variables or local-only config files for private values.
- Record only sanitized architecture assumptions in tracked project docs.

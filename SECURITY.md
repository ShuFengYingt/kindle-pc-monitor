# Security policy

## Supported version

Only the latest `main` branch and the latest GitHub release are supported.

## Reporting a vulnerability

Please use GitHub's private vulnerability reporting / Security Advisory
feature. Do not post credentials, private IP layouts, or diagnostic logs in a
public issue.

## Network model

The metrics endpoint has no authentication. The installer limits inbound TCP
access to the local subnet with Windows Firewall. Do not expose the configured
port to the public Internet, forward it through a router, or bind it to an
untrusted network without adding authentication and TLS.

The API exposes hardware utilization, uptime, local/gateway addresses and can
request one of two optional iGame lighting modes. It does not expose files or
provide arbitrary command execution.

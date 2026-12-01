Existing org API connections with MMR pull, MMR push or promotion push turned on stop
sending outbound traffic when this release is deployed. They stay paused until their
destination consents. Direction switches stay on, and the connections show the reason
`destination_consent_required`. Org admins request consent from the connection's
consent card. The destination must implement the challenge receiver and hello
described in [Org API connections](docs/features/org-api-connections.md#destination-consent).
MMR changes made during the pause are kept and delivered once consent is granted.

Deployment-managed promotion sync that has not been adopted is unchanged. Adopted
promotion streams are paused like other connections. If the destination cannot yet
send a hello, an operator can run `python manage.py attest_destination_consent` for the
org's adopted connection when it points at the deployment adaptor origin. This
attestation lasts 30 days. Operators can block destinations with
`ORG_API_CONSENT_BLOCKED_ORIGINS` or `python manage.py org_api_origin_suppression`. See
[Operating org API connections](docs/deployment/org-api-connections.md#destination-consent-upgrade).

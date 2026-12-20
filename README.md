# kasaplugmon
Watch a Kasa Smart Plug and make sure it stays on

Every INTERVAL seconds, kasaplugmon checks the plug at PLUG_IP and switches it back on if it is off. It talks to the plug directly on your LAN; nothing goes through TP-Link's cloud.

## Plugs and firmware (0.4.0)

As of 0.4.0, kasaplugmon uses current python-kasa (0.13).

- Plugs on older firmware (the original, unauthenticated local protocol) work with no extra settings, same as before.
- Plugs on newer firmware, and Tapo plugs, use TP-Link's newer authenticated local protocol. For those, also pass KASA_USERNAME and KASA_PASSWORD (your TP-Link / Kasa app login).

kasaplugmon first sends a UDP discovery probe to PLUG_IP to work out which protocol the plug speaks. If your network blocks that, it falls back to connecting directly with the original protocol (startup takes about 5 seconds longer).

## Settings

- PLUG_IP (required): the plug's address.
- KASA_USERNAME / KASA_PASSWORD: only for plugs on newer firmware, see above.
- INTERVAL (seconds, default 300): how often to check the plug.
- DEBUG=1 for more detail in the logs.

If the plug is unreachable, kasaplugmon logs a warning and tries again on the next check instead of exiting.

## Health check

The image has a Docker HEALTHCHECK: the container shows as `unhealthy` if it hasn't checked the plug successfully for 2 x INTERVAL plus 5 minutes.

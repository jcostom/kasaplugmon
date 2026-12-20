#!/usr/bin/env python3
"""kasaplugmon - watch a Kasa smart plug and switch it back on if it goes off."""

import asyncio
import logging
import os
import signal
import sys
import time

from kasa import (AuthenticationError, Credentials, Device, DeviceConfig,
                  Discover, KasaException)

VER = '0.4.0'
USER_AGENT = f'kasaplugmon/{VER}'
HEARTBEAT = '/tmp/kasaplugmon.heartbeat'
PLUG_TIMEOUT = 10  # seconds for each plug request

logger = logging.getLogger('kasaplugmon')


# --- Configuration ---

def env(name: str, default: str = '') -> str:
    return os.getenv(name) or default


def env_flag(name: str) -> bool:
    return env(name, default='0') not in ('0', 'false', 'False', 'no')


def load_settings() -> dict:
    s = {
        'plug_ip': env('PLUG_IP'),
        'kasa_username': env('KASA_USERNAME'),
        'kasa_password': env('KASA_PASSWORD'),
    }
    if not s['plug_ip']:
        raise ValueError('PLUG_IP is required')
    if bool(s['kasa_username']) != bool(s['kasa_password']):
        raise ValueError('set both KASA_USERNAME and KASA_PASSWORD, or neither')
    try:
        s['interval'] = int(env('INTERVAL', default='300'))
    except ValueError as e:
        raise ValueError(f'INTERVAL must be an integer ({e})')
    if s['interval'] < 1:
        raise ValueError('INTERVAL must be at least 1')
    return s


# --- The plug ---

class Plug:
    """Keeps one connection to the plug, and reconnects after errors."""

    def __init__(self, host: str, username: str = '', password: str = ''):
        self.host = host
        self.credentials = Credentials(username, password) if username else None
        self.config: DeviceConfig | None = None  # what worked last time
        self.dev: Device | None = None

    async def _connect(self) -> Device:
        if self.config is not None:
            return await Device.connect(config=self.config)

        # Discovery works out which protocol the plug speaks: older firmware
        # uses the original local protocol, newer firmware (and Tapo) KLAP,
        # which needs your TP-Link account details.
        dev = None
        try:
            dev = await Discover.discover_single(self.host, credentials=self.credentials,
                                                 timeout=PLUG_TIMEOUT)
        except AuthenticationError:
            raise
        except KasaException as e:
            logger.debug(f'Discovery of {self.host} failed: {e}')
        if dev is None:
            # Discovery uses UDP, which some networks block. Fall back to
            # connecting directly with the original protocol.
            logger.debug(f'Connecting to {self.host} directly.')
            dev = await Device.connect(config=DeviceConfig(
                host=self.host, credentials=self.credentials, timeout=PLUG_TIMEOUT))
        return dev

    async def connect(self) -> Device:
        dev = await self._connect()
        try:
            await dev.update()
        except BaseException:
            await dev.disconnect()
            raise
        if self.config is None:
            logger.info(f'Connected to {dev.alias!r} ({dev.model}) at {self.host}.')
        self.config = dev.config
        self.dev = dev
        return dev

    async def disconnect(self) -> None:
        if self.dev is not None:
            try:
                await self.dev.disconnect()
            except Exception:
                pass
            self.dev = None

    async def ensure_on(self) -> None:
        if self.dev is None:
            dev = await self.connect()
        else:
            dev = self.dev
            await dev.update()
        if dev.is_on:
            logger.debug('Plug state was on.')
        else:
            logger.info('Plug state was off; switching it on.')
            await dev.turn_on()
            logger.info('Plug turned on.')


# --- Health ---

def touch_heartbeat() -> None:
    try:
        with open(HEARTBEAT, 'w') as f:
            f.write(str(time.time()))
    except OSError:
        pass


def healthcheck() -> int:
    """Exit status for Docker's HEALTHCHECK: 0 if the plug was checked recently."""
    try:
        interval = int(os.getenv('INTERVAL') or 300)
        age = time.time() - os.path.getmtime(HEARTBEAT)
    except (OSError, ValueError):
        return 1
    return 0 if age < 2 * interval + 300 else 1


# --- Main loop ---

async def run(s: dict, stop: asyncio.Event) -> None:
    plug = Plug(s['plug_ip'], s['kasa_username'], s['kasa_password'])

    while not stop.is_set():
        try:
            await plug.ensure_on()
            touch_heartbeat()
        except AuthenticationError as e:
            logger.warning(f'Plug rejected the login ({e}). '
                           'Check KASA_USERNAME / KASA_PASSWORD.')
            await plug.disconnect()
        except (KasaException, OSError, asyncio.TimeoutError) as e:
            logger.warning(f'Could not reach plug {s["plug_ip"]}: {e}')
            await plug.disconnect()
        except Exception:  # a bug; log it and keep running
            logger.exception('Unexpected error')
            await plug.disconnect()

        try:
            await asyncio.wait_for(stop.wait(), timeout=s['interval'])
        except asyncio.TimeoutError:
            pass

    await plug.disconnect()


async def amain(s: dict) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    # docker stop sends SIGTERM; finish cleanly instead of waiting to be killed.
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await run(s, stop)


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == '--healthcheck':
        return healthcheck()

    debug = env_flag('DEBUG')
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO,
                        format='[%(levelname)s] %(asctime)s %(message)s',
                        datefmt='[%d %b %Y %H:%M:%S %Z]')
    # Protocol chatter at DEBUG; keep it quiet so DEBUG=1 stays readable.
    for name in ('kasa', 'asyncio'):
        logging.getLogger(name).setLevel(logging.WARNING)

    logger.info(f'Startup {USER_AGENT}.')
    try:
        s = load_settings()
    except ValueError as e:
        logger.error(f'Configuration error: {e}. Exiting.')
        return 1

    asyncio.run(amain(s))
    logger.info('Stopped.')
    return 0


if __name__ == '__main__':
    sys.exit(main())

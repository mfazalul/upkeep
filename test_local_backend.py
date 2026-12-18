import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from custom_components.upkeep.backend import LocalBackend


class TestLocalBackend(unittest.IsolatedAsyncioTestCase):
    async def test_requests_use_current_home_assistant_local_date(self):
        with TemporaryDirectory() as folder:
            hass = SimpleNamespace(
                config=SimpleNamespace(path=lambda *parts: Path(folder).joinpath(*parts)),
                async_add_executor_job=asyncio.to_thread,
            )
            instant = datetime(2026, 12, 19, 1, tzinfo=timezone.utc)
            now = Mock(side_effect=[
                instant.astimezone(timezone(timedelta(hours=-5))),
                instant.astimezone(timezone(timedelta(hours=1))),
            ])
            backend = await hass.async_add_executor_job(LocalBackend, hass, now)

            first = await backend.request("GET", "/api/data")
            second = await backend.request("GET", "/api/data")

            self.assertEqual(first["today"], "2026-12-18")
            self.assertEqual(second["today"], "2026-12-19")
            self.assertEqual(now.call_count, 2)

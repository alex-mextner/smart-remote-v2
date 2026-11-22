"""Server-side expiry uses real HA command decorators/schema, no owner devices."""

from pathlib import Path
from types import SimpleNamespace
import sys
import time
import unittest
from unittest.mock import Mock, patch
from homeassistant.exceptions import Unauthorized

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'integration'))
from custom_components.smart_remote_v2.const import DOMAIN
from custom_components.smart_remote_v2.websocket import position


class PositionExpiryTests(unittest.TestCase):
    def message(self, expiry):
        return position._ws_schema(dict(id=1,type='smart_remote_v2/position',
            ieee='00:11:22:33:44:55:66:77',position_m=[1,2,3],frame_id='room:demo',
            accuracy_m=.1,valid_for_s=1.,expires_at_unix_ms=expiry))

    def test_server_rejects_pose_that_expired_in_transit(self):
        runtime = SimpleNamespace(set_position=Mock())
        hass = SimpleNamespace(data={DOMAIN:runtime})
        connection = SimpleNamespace(user=SimpleNamespace(is_admin=True),send_result=Mock())
        with patch('custom_components.smart_remote_v2.websocket.time.time',return_value=100.):
            with self.assertRaises(ValueError): position(hass,connection,self.message(99999))
        runtime.set_position.assert_not_called()
        connection.send_result.assert_not_called()

    def test_server_shortens_remaining_validity(self):
        runtime = SimpleNamespace(set_position=Mock())
        hass = SimpleNamespace(data={DOMAIN:runtime})
        connection = SimpleNamespace(user=SimpleNamespace(is_admin=True),send_result=Mock())
        with patch('custom_components.smart_remote_v2.websocket.time.time',return_value=100.):
            position(hass,connection,self.message(100100))
        self.assertAlmostEqual(runtime.set_position.call_args.args[-1], .1)
        connection.send_result.assert_called_once_with(1)

    def test_non_admin_cannot_publish_even_fresh_pose(self):
        runtime = SimpleNamespace(set_position=Mock())
        hass = SimpleNamespace(data={DOMAIN:runtime})
        connection = SimpleNamespace(user=SimpleNamespace(is_admin=False),send_result=Mock(),send_error=Mock())
        with self.assertRaises(Unauthorized):
            position(hass,connection,self.message(int((time.time()+.1)*1000)))
        runtime.set_position.assert_not_called()
        connection.send_result.assert_not_called()


if __name__ == '__main__': unittest.main()

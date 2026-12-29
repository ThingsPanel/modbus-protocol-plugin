import unittest
from unittest.mock import patch
import official
class Gate(unittest.TestCase):
    def test_hold(self):
        with patch.object(official,'NEW',{'state':'HOLD'}):
            with self.assertRaises(AssertionError):official.require_live()
    def test_old_fetch_allowlist(self):
        base='https://github.com/ThingsPanel/thingspanel-installer/releases/download/plugin-connectors-v1.0.12/'
        self.assertEqual(official.old_url('https://install.thingspanel.io/plugins/connectors/catalog-linux-amd64.json.sig'),base+'catalog-linux-amd64.json.sig')
        self.assertEqual(official.old_url(base+'modbus-image-linux-amd64.tar'),base+'modbus-image-linux-amd64.tar')
        for url in (base+'../bad',base+'x?secret=1',base+'x/evil','https://malicious.invalid/catalog-linux-amd64.json'):
            with self.assertRaises(AssertionError):official.old_url(url)
    def test_changed_entry_rejected(self):
        c=dict(release_tag='plugin-connectors-v1.0.13',version='1.6.9',target_platform='linux/amd64',agent_sha256=official.AGENT,plugins=[{'id':x} for x in official.OLD['ids']])
        with self.assertRaises(AssertionError):official.checked_catalog(c)
if __name__=='__main__':unittest.main()

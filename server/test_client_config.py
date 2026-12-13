import copy
import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import urlopen

from server.client_config import client_config_for_version, default_config, load_client_config, load_launch_ad_config, next_prediction_status, validate_config


class ClientConfigTests(unittest.TestCase):
    def test_launch_ad_defaults_off_and_does_not_expand_existing_strict_config(self):
        value = load_launch_ad_config({})
        self.assertEqual(value, {'enabled': False, 'type': 'interstitial', 'unitId': '', 'allowedVersions': ['3.0.2', '3.0.3', '3.0.4', '3.0.5', '3.0.6', '3.0.7', '3.0.8', '3.0.9', '3.1.0', '3.1.1']})
        self.assertEqual(set(default_config()), {'configVersion', 'ads', 'featureGates'})

    def test_launch_ad_accepts_own_unit_and_rejects_invalid_values_without_echo(self):
        value = {'enabled': True, 'type': 'interstitial', 'unitId': 'adunit-launchTest', 'allowedVersions': ['3.0.2']}
        self.assertEqual(load_launch_ad_config({'CLIENT_LAUNCH_AD_CONFIG_JSON': json.dumps(value)}), value)
        for bad in [dict(value, type='rewarded-video'), dict(value, unitId=''),
                    dict(value, enabled='true'), dict(value, allowedVersions=['latest']),
                    dict(value, extra='private-marker'), []]:
            with self.assertRaisesRegex(ValueError, '^启动广告配置无效$'):
                load_launch_ad_config({'CLIENT_LAUNCH_AD_CONFIG_JSON': json.dumps(bad)})

    def test_defaults_are_disabled_and_free(self):
        value = load_client_config({})
        self.assertEqual(value['configVersion'], 'ads-v2-5')
        self.assertFalse(value['ads']['enabled'])
        self.assertEqual(len(value['ads']['placements']), 5)
        self.assertIn('quotes_top', value['ads']['placements'])
        self.assertIn('3.1.0', value['ads']['allowedVersions'])
        self.assertIn('3.1.1', value['ads']['allowedVersions'])
        self.assertTrue(all(not v['enabled'] for v in value['ads']['placements'].values()))
        self.assertTrue(all(v['mode'] == 'free' for v in value['featureGates'].values()))

    def test_legacy_four_placement_environment_remains_compatible(self):
        value = default_config()
        value['configVersion'] = 'ads-v2-4'
        value['ads']['placements'].pop('quotes_top')
        loaded = load_client_config({'CLIENT_ADS_CONFIG_JSON': json.dumps(value)})
        self.assertEqual(set(loaded['ads']['placements']), {'home_history_below', 'prediction_footer', 'stock_simulation_above', 'monitor_footer'})

    def test_quote_native_slot_can_be_configured_independently(self):
        value = default_config()
        value['ads']['enabled'] = True
        value['ads']['placements']['quotes_top'] = {'enabled': True, 'type': 'ad-custom', 'unitId': 'adunit-quoteTest'}
        loaded = load_client_config({'CLIENT_ADS_CONFIG_JSON': json.dumps(value)})
        self.assertEqual(loaded['ads']['placements']['quotes_top']['unitId'], 'adunit-quoteTest')

    def test_client_config_projects_five_slots_for_new_clients_and_four_for_legacy(self):
        value = default_config()
        value['ads']['enabled'] = True
        value['ads']['allowedVersions'] = ['3.1.0', '3.1.1']
        for feature, slot in value['ads']['rewarded'].items():
            slot.update(enabled=True, unitId='adunit-test001')
            value['featureGates'][feature]['mode'] = 'rewarded'
        value['ads']['placements']['quotes_top'] = {
            'enabled': True, 'type': 'ad-custom', 'unitId': 'adunit-quoteTest',
        }
        env = {'CLIENT_ADS_CONFIG_JSON': json.dumps(value)}
        legacy = client_config_for_version('3.1.0', env)
        self.assertEqual(set(legacy['ads']['placements']), {
            'home_history_below', 'prediction_footer', 'stock_simulation_above', 'monitor_footer',
        })
        self.assertEqual(legacy['ads']['allowedVersions'], ['3.1.0', '3.1.1'])
        self.assertEqual(legacy['ads']['rewarded'], value['ads']['rewarded'])
        self.assertEqual(legacy['featureGates'], {
            'simulation_10d': {'mode': 'free'}, 'prediction_next': {'mode': 'free'},
        })
        current = client_config_for_version('3.1.1', env)
        self.assertIn('quotes_top', current['ads']['placements'])
        self.assertTrue(current['ads']['placements']['quotes_top']['enabled'])
        self.assertEqual(current['featureGates'], value['featureGates'])
        self.assertEqual(set(client_config_for_version('', env)['ads']['placements']), set(legacy['ads']['placements']))
        self.assertEqual(client_config_for_version('', env)['featureGates'], legacy['featureGates'])
        self.assertEqual(client_config_for_version('3.0.9', env)['featureGates'], legacy['featureGates'])
        self.assertIn('quotes_top', client_config_for_version('3.1.2', env)['ads']['placements'])

    def test_310_video_features_are_free_without_disabling_template_ads(self):
        value = default_config()
        value['ads']['enabled'] = True
        value['ads']['allowedVersions'] = ['3.1.0', '3.1.1']
        for key, slot in value['ads']['placements'].items():
            slot.update(enabled=True, unitId='adunit-test001')
        for feature, slot in value['ads']['rewarded'].items():
            slot.update(enabled=True, unitId='adunit-test001')
            value['featureGates'][feature]['mode'] = 'rewarded'
        legacy = client_config_for_version('3.1.0', {'CLIENT_ADS_CONFIG_JSON': json.dumps(value)})
        self.assertTrue(legacy['ads']['enabled'])
        self.assertTrue(all(slot['enabled'] for slot in legacy['ads']['placements'].values()))
        self.assertEqual(len(legacy['ads']['placements']), 4)
        self.assertTrue(all(slot['enabled'] for slot in legacy['ads']['rewarded'].values()))
        self.assertTrue(all(gate['mode'] == 'free' for gate in legacy['featureGates'].values()))

    def test_valid_rewarded_configuration(self):
        value = default_config()
        value['ads']['enabled'] = True
        for slot in value['ads']['rewarded'].values():
            slot.update(enabled=True, unitId='adunit-test001')
        for gate in value['featureGates'].values():
            gate['mode'] = 'rewarded'
        self.assertEqual(load_client_config({'CLIENT_ADS_CONFIG_JSON': json.dumps(value)}), value)

    def test_rejects_malformed_configuration_without_echoing_values(self):
        cases = [None, [], {}, {'secret': 'private-example'}]
        for path, bad in [
            (('ads', 'enabled'), 'true'), (('ads', 'cacheTtlSeconds'), True),
            (('ads', 'cacheTtlSeconds'), 3600), (('ads', 'allowedVersions'), ['latest']),
            (('ads', 'placements', 'home_history_below'), {'enabled': True, 'type': 'ad-custom', 'unitId': ''}),
            (('featureGates', 'simulation_10d'), {'mode': 'rewarded'}),
        ]:
            value = default_config()
            node = value
            for key in path[:-1]:
                node = node[key]
            node[path[-1]] = bad
            cases.append(value)
        for value in cases:
            with self.subTest(value_type=type(value)):
                with self.assertRaisesRegex(ValueError, '^广告配置无效$'):
                    validate_config(value)
        with self.assertRaisesRegex(ValueError, '^广告配置无效$'):
            load_client_config({'CLIENT_ADS_CONFIG_JSON': 'private-invalid-json'})

    def test_independent_slots_and_no_unknown_fields(self):
        value = default_config()
        value['ads']['placements']['unexpected'] = {}
        with self.assertRaises(ValueError):
            validate_config(value)
        value = default_config()
        value['ads']['placements']['monitor_footer']['unitId'] = 'https://example.test/secret'
        with self.assertRaises(ValueError):
            validate_config(value)

    def test_metadata_does_not_disclose_items_and_allows_empty_ready_pool(self):
        payload = {'nextDayAvailable': True, 'dataUnavailable': False, 'datasetStatus': 'ready',
                   'datasetQuoteComplete': True, 'targetTradeDate': '20261113',
                   'dataStage': 'initial', 'items': [{'ts_code': '000001.SZ'}]}
        for stage in ('initial', 'formal'):
            for items in ([], payload['items']):
                value = dict(payload, dataStage=stage, items=items)
                result = next_prediction_status(value)
                self.assertTrue(result['available'])
                self.assertEqual(set(result), {'available', 'targetTradeDate', 'dataStage', 'reason'})
        for key, value in [('datasetStatus', 'failed'), ('dataUnavailable', True),
                           ('datasetQuoteComplete', False), ('nextDayAvailable', False),
                           ('targetTradeDate', ''), ('dataStage', 'realtime')]:
            with self.subTest(key=key):
                self.assertFalse(next_prediction_status(dict(payload, **{key: value}))['available'])


class ClientConfigHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from server.app import ApiHandler
        cls.http = ThreadingHTTPServer(('127.0.0.1', 0), ApiHandler)
        cls.thread = threading.Thread(target=cls.http.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = 'http://127.0.0.1:' + str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown()
        cls.http.server_close()
        cls.thread.join()

    def test_configuration_http_never_reads_business_resources(self):
        with patch('server.app.SERVICE', new=Mock()) as service, patch.dict('os.environ', {'CLIENT_ADS_CONFIG_JSON': ''}):
            with urlopen(self.base + '/api/client-config', timeout=3) as response:
                self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
                body = json.load(response)
            self.assertEqual(body['code'], 0)
            self.assertEqual(body['data']['configVersion'], 'ads-v2-5')
            self.assertNotIn('quotes_top', body['data']['ads']['placements'])
            with urlopen(self.base + '/api/client-config?version=3.1.1', timeout=3) as response:
                current = json.load(response)
            self.assertIn('quotes_top', current['data']['ads']['placements'])
            self.assertEqual(service.mock_calls, [])

    def test_configuration_http_preserves_both_client_generations(self):
        value = default_config()
        value['ads']['enabled'] = True
        value['ads']['allowedVersions'] = ['3.1.0', '3.1.1']
        for slot in value['ads']['placements'].values():
            slot.update(enabled=True, unitId='adunit-test001')
        for feature, slot in value['ads']['rewarded'].items():
            slot.update(enabled=True, unitId='adunit-test001')
            value['featureGates'][feature]['mode'] = 'rewarded'
        value['ads']['placements']['quotes_top'] = {
            'enabled': True, 'type': 'ad-custom', 'unitId': 'adunit-quoteTest',
        }
        with patch.dict('os.environ', {'CLIENT_ADS_CONFIG_JSON': json.dumps(value)}):
            with urlopen(self.base + '/api/client-config?version=3.1.0', timeout=3) as response:
                old_client = json.load(response)['data']
            with urlopen(self.base + '/api/client-config?version=3.1.1', timeout=3) as response:
                new_client = json.load(response)['data']
        self.assertEqual(len(old_client['ads']['placements']), 4)
        self.assertNotIn('quotes_top', old_client['ads']['placements'])
        self.assertEqual(len(new_client['ads']['placements']), 5)
        self.assertEqual(old_client['ads']['allowedVersions'], ['3.1.0', '3.1.1'])
        self.assertEqual(new_client['ads']['allowedVersions'], ['3.1.0', '3.1.1'])
        self.assertTrue(old_client['ads']['enabled'])
        self.assertEqual(set(old_client['ads']['placements']), {
            'home_history_below', 'prediction_footer', 'stock_simulation_above', 'monitor_footer',
        })
        self.assertTrue(all(slot['enabled'] for slot in old_client['ads']['placements'].values()))
        self.assertTrue(all(gate['mode'] == 'free' for gate in old_client['featureGates'].values()))
        self.assertTrue(all(gate['mode'] == 'rewarded' for gate in new_client['featureGates'].values()))
        self.assertTrue(all(slot['enabled'] for slot in new_client['ads']['rewarded'].values()))

    def test_launch_ad_configuration_is_independent_read_only_and_defaults_off(self):
        with patch('server.app.SERVICE', new=Mock()) as service, patch.dict('os.environ', {'CLIENT_LAUNCH_AD_CONFIG_JSON': ''}):
            with urlopen(self.base + '/api/launch-ad-config', timeout=3) as response:
                self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
                body = json.load(response)
            self.assertFalse(body['data']['enabled'])
            self.assertEqual(body['data']['type'], 'interstitial')
            self.assertEqual(service.mock_calls, [])

    def test_invalid_launch_ad_config_http_is_sanitized(self):
        with patch.dict('os.environ', {'CLIENT_LAUNCH_AD_CONFIG_JSON': 'private-marker'}):
            with self.assertRaises(HTTPError) as result:
                urlopen(self.base + '/api/launch-ad-config', timeout=3)
            self.assertEqual(result.exception.code, 503)
            self.assertNotIn('private-marker', result.exception.read().decode())

    def test_invalid_configuration_http_is_sanitized(self):
        with patch.dict('os.environ', {'CLIENT_ADS_CONFIG_JSON': 'private-marker'}):
            with self.assertRaises(HTTPError) as result:
                urlopen(self.base + '/api/client-config', timeout=3)
            self.assertEqual(result.exception.code, 503)
            body = result.exception.read().decode()
            self.assertNotIn('private-marker', body)

    def test_next_metadata_http_uses_existing_read_only_snapshot(self):
        payload = {'nextDayAvailable': True, 'datasetQuoteComplete': True, 'datasetStatus': 'ready',
                   'targetTradeDate': '20261113', 'dataStage': 'initial',
                   'items': [{'name': 'must-not-leak'}]}
        with patch('server.app.SERVICE', new=Mock()) as service:
            service.predictions.return_value = payload
            with urlopen(self.base + '/api/predictions/next-status', timeout=3) as response:
                body = json.load(response)
            self.assertTrue(body['data']['available'])
            self.assertNotIn('must-not-leak', json.dumps(body))
            service.predictions.assert_called_once_with('next_day')
            self.assertEqual(len(service.mock_calls), 1)

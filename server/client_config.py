"""Public ad configuration. No market/storage dependency; no secret values returned."""
import json
import os
import re

DISPLAY_PLACEMENTS = ('home_history_below', 'prediction_footer', 'stock_simulation_above', 'monitor_footer', 'quotes_top')
LEGACY_DISPLAY_PLACEMENTS = DISPLAY_PLACEMENTS[:-1]
REWARDED_FEATURES = ('simulation_10d', 'prediction_next')


def default_config():
    return {'configVersion': 'ads-v2-5', 'ads': {
        'enabled': False, 'allowedVersions': ['2.0.0', '2.0.1', '2.0.2', '2.0.3', '2.0.4', '2.0.5', '2.0.6', '2.0.7', '3.0.0', '3.0.1', '3.0.2', '3.0.3', '3.0.4', '3.0.5', '3.0.6', '3.0.7', '3.0.8', '3.0.9', '3.1.0', '3.1.1'], 'cacheTtlSeconds': 600,
        'placements': {key: {'enabled': False, 'type': 'ad-custom', 'unitId': ''} for key in DISPLAY_PLACEMENTS},
        'rewarded': {key: {'enabled': False, 'type': 'rewarded-video', 'unitId': ''} for key in REWARDED_FEATURES}},
        'featureGates': {key: {'mode': 'free'} for key in REWARDED_FEATURES}}


def validate_config(value):
    def require(condition):
        if not condition:
            raise ValueError('广告配置无效')

    try:
        require(isinstance(value, dict) and set(value) == {'configVersion', 'ads', 'featureGates'})
        require(isinstance(value['configVersion'], str) and re.fullmatch(r'[A-Za-z0-9._-]{1,80}', value['configVersion']))
        ads = value['ads']
        require(isinstance(ads, dict) and set(ads) == {'enabled', 'allowedVersions', 'cacheTtlSeconds', 'placements', 'rewarded'})
        require(type(ads['enabled']) is bool)
        require(type(ads['cacheTtlSeconds']) is int and ads['cacheTtlSeconds'] == 600)
        require(isinstance(ads['allowedVersions'], list) and 1 <= len(ads['allowedVersions']) <= 20)
        require(all(isinstance(v, str) and re.fullmatch(r'\d+\.\d+\.\d+', v) for v in ads['allowedVersions']))
        require(isinstance(ads.get('placements'), dict))
        placement_keys = set(ads['placements'])
        require(placement_keys == set(DISPLAY_PLACEMENTS) or placement_keys == set(LEGACY_DISPLAY_PLACEMENTS))
        for group, keys, kind in [('placements', DISPLAY_PLACEMENTS, 'ad-custom'), ('rewarded', REWARDED_FEATURES, 'rewarded-video')]:
            require(isinstance(ads[group], dict))
            if group == 'placements':
                require(set(ads[group]) == set(DISPLAY_PLACEMENTS) or set(ads[group]) == set(LEGACY_DISPLAY_PLACEMENTS))
            else:
                require(set(ads[group]) == set(keys))
            for slot in ads[group].values():
                require(isinstance(slot, dict) and set(slot) == {'enabled', 'type', 'unitId'})
                require(type(slot['enabled']) is bool and slot['type'] == kind)
                require(isinstance(slot['unitId'], str))
                require(not slot['unitId'] or re.fullmatch(r'adunit-[A-Za-z0-9]{1,64}', slot['unitId']))
                require(not slot['enabled'] or bool(slot['unitId']))
        gates = value['featureGates']
        require(isinstance(gates, dict) and set(gates) == set(REWARDED_FEATURES))
        for feature, gate in gates.items():
            require(isinstance(gate, dict) and set(gate) == {'mode'} and gate['mode'] in ('free', 'rewarded'))
            require(gate['mode'] != 'rewarded' or (ads['enabled'] and ads['rewarded'][feature]['enabled']))
    except (ValueError, TypeError, KeyError, AttributeError):
        raise ValueError('广告配置无效') from None
    return value


def load_client_config(environ=None):
    raw = (os.environ if environ is None else environ).get('CLIENT_ADS_CONFIG_JSON', '')
    if not raw:
        return default_config()
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        raise ValueError('广告配置无效') from None
    return validate_config(value)


def client_config_for_version(version, environ=None):
    """Project placement schema and video gates for the requesting client.

    3.1.1 added the quote-page slot. Older clients validate the placement keys
    strictly, so they must keep receiving the four slots they understand while
    sharing the same cloud display-ad configuration. 3.1.0's rewarded-video
    player cannot reliably replay, so it receives free access to both features;
    3.1.1 and later clients retain their configured video gates.
    """
    config = load_client_config(environ)
    try:
        parts = tuple(int(part) for part in str(version or '').split('.'))
        current_schema = len(parts) == 3 and parts >= (3, 1, 1)
    except (TypeError, ValueError):
        current_schema = False
    result = config
    if not current_schema:
        result = {**result, 'featureGates': {feature: {'mode': 'free'} for feature in REWARDED_FEATURES}}
    if current_schema or set(config['ads']['placements']) == set(LEGACY_DISPLAY_PLACEMENTS):
        return result
    return {
        **config,
        'featureGates': result['featureGates'],
        'ads': {
            **config['ads'],
            'placements': {key: config['ads']['placements'][key] for key in LEGACY_DISPLAY_PLACEMENTS},
        },
    }


def load_launch_ad_config(environ=None):
    """Independent startup config keeps existing strict client-config consumers compatible."""
    raw = (os.environ if environ is None else environ).get('CLIENT_LAUNCH_AD_CONFIG_JSON', '')
    if not raw:
        return {'enabled': False, 'type': 'interstitial', 'unitId': '', 'allowedVersions': ['3.0.2', '3.0.3', '3.0.4', '3.0.5', '3.0.6', '3.0.7', '3.0.8', '3.0.9', '3.1.0', '3.1.1']}
    try:
        value = json.loads(raw)
        if not isinstance(value, dict) or set(value) != {'enabled', 'type', 'unitId', 'allowedVersions'}:
            raise ValueError()
        if type(value['enabled']) is not bool or value['type'] != 'interstitial':
            raise ValueError()
        unit = value['unitId']
        if not isinstance(unit, str) or (unit and not re.fullmatch(r'adunit-[A-Za-z0-9]{1,64}', unit)):
            raise ValueError()
        if value['enabled'] and not unit:
            raise ValueError()
        versions = value['allowedVersions']
        if not isinstance(versions, list) or not 1 <= len(versions) <= 20:
            raise ValueError()
        if not all(isinstance(v, str) and re.fullmatch(r'\d+\.\d+\.\d+', v) for v in versions):
            raise ValueError()
        return value
    except (ValueError, TypeError, KeyError):
        raise ValueError('启动广告配置无效') from None


def next_prediction_status(payload):
    """Metadata only, NOT proof of video completion or API authorization."""
    target = str(payload.get('targetTradeDate') or '')
    available = bool(payload.get('nextDayAvailable') is True
                     and not payload.get('dataUnavailable')
                     and payload.get('datasetStatus') == 'ready'
                     and payload.get('dataStage') in ('initial', 'formal')
                     and payload.get('datasetQuoteComplete') is True
                     and re.fullmatch(r'\d{8}', target))
    return {'available': available, 'targetTradeDate': target if available else '',
            'dataStage': payload.get('dataStage', '') if available else '',
            'reason': '' if available else (payload.get('nextDayReason') or '次日预测数据暂不可用')}

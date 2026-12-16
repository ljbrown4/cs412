'''Map basemap configuration for the shared browser renderer.'''
import os
from django import template
from django.conf import settings
register=template.Library()

@register.simple_tag
def archive_map_config():
    '''read browser map settings, including an optional private settings file'''
    from importlib import import_module
    private = None
    package = getattr(settings, 'SETTINGS_MODULE', '').rpartition('.')[0]
    if package:
        module = package + '.mail_settings'
        try:
            private = import_module(module)
        except ModuleNotFoundError as error:
            if error.name != module:
                raise
    def value(name, default=''):
        return str(getattr(settings, name, '') or os.environ.get(name, '') or getattr(private, name, '') or default).strip()
    return {'carto_key': value('CARTO_BASEMAPS_KEY'), 'google_key': value('GOOGLE_MAPS_API_KEY'), 'google_map_id': value('GOOGLE_MAPS_MAP_ID', 'DEMO_MAP_ID')}


@register.filter
def money(value):
    '''format displayed currency with commas and two decimal places'''
    from decimal import Decimal, InvalidOperation
    try:
        amount = Decimal(str(value))
        return format(amount, ',.2f') if amount.is_finite() else '—'
    except (InvalidOperation, TypeError, ValueError):
        return '—'


@register.filter
def money_input(value):
    '''number inputs need two decimals without grouping commas'''
    return money(value).replace(',', '') if value is not None else ''

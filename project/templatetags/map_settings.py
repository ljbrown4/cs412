'''Map basemap configuration for the shared browser renderer.'''
import os
from django import template
from django.conf import settings
register=template.Library()

@register.simple_tag
def archive_map_config():
    key=getattr(settings,'CARTO_BASEMAPS_KEY','') or os.environ.get('CARTO_BASEMAPS_KEY','')
    return {'carto_key':key}

"""Small template helpers for the shared list pages (filters + pagination)."""
from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def url_replace(context, **kwargs):
    """Current query string with some keys replaced, e.g. {% url_replace page=2 %} keeps the filters."""
    request = context.get('request')
    query = request.GET.copy() if request is not None else {}
    for key, value in kwargs.items():
        if value in (None, ''):
            query.pop(key, None)
        else:
            query[key] = value
    return query.urlencode()

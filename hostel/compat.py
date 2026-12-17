"""
Compatibility fixes applied once at start-up (see HostelConfig.ready).

Python 3.14 + Django 4.2
------------------------
Django 4.2 copies template contexts with ``copy(super())``. Python 3.14 no longer
allows that, so every page that copies a context (the Django admin change lists,
inclusion tags and the test client) crashed with::

    AttributeError: 'super' object has no attribute 'dicts'

Django 5.2.8 fixed this upstream. Until the project moves to Django 5.2 we install
the same fix here. It only runs on Python 3.14+ with an older Django, and is a no-op
everywhere else.
"""
import sys
from copy import copy


def patch_template_context_copy():
    import django
    from django.template import context as ctx

    if sys.version_info < (3, 14) or django.VERSION >= (5, 2, 8):
        return
    if getattr(ctx.BaseContext, '_uniadmin_copy_patched', False):
        return

    def base_copy(self):
        duplicate = object.__new__(self.__class__)
        duplicate.__dict__ = copy(self.__dict__)
        duplicate.dicts = self.dicts[:]
        return duplicate

    def context_copy(self):
        duplicate = base_copy(self)
        duplicate.render_context = copy(self.render_context)
        return duplicate

    ctx.BaseContext.__copy__ = base_copy
    ctx.Context.__copy__ = context_copy
    ctx.BaseContext._uniadmin_copy_patched = True

"""Select the approved private overlay renderer when built for private edition, else public renderer."""

import os
import sys

from .edition import is_private


def _select_backend():
    mode = '' if getattr(sys, 'frozen', False) else os.environ.get('COUNTER_RENDERER', '').strip().casefold()
    if mode != 'public' and (mode == 'private' or is_private()):
        try:
            from . import document, invoice_layout
            return document, invoice_layout
        except ImportError as error:
            raise RuntimeError('The approved private renderer must be provisioned for this edition.') from error
    from . import public_document
    return public_document, public_document


_doc, _layout = _select_backend()

HEIGHT = _doc.HEIGHT
WIDTH = _doc.WIDTH
Document = _doc.Document
Paper = _doc.Paper
export_archived_pdf = _doc.export_archived_pdf
export_pdf = _doc.export_pdf
print_document = _doc.print_document
render = _doc.render
write_pdf = _doc.write_pdf

FONT_SCALE = _layout.FONT_SCALE
LEFT_ALIGN = _layout.LEFT_ALIGN
face = _layout.face
wrapped_layout = _layout.wrapped_layout

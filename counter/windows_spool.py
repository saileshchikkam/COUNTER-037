"""Send archived PDF page images to the printer selected in the Windows dialog."""

import ctypes as C
from ctypes import wintypes as W

from PySide6.QtGui import QImage

from .domain import require


DM_ORIENTATION, DM_PAPERSIZE, DM_PAPERLENGTH, DM_PAPERWIDTH, DM_COPIES = 1, 2, 4, 8, 256
DM_OUT_BUFFER, DM_IN_BUFFER = 2, 8
PORTRAIT, A4 = 1, 9
HORZRES, VERTRES, LOGPIXELSX, LOGPIXELSY = 8, 10, 88, 90
HALFTONE, DIB_RGB_COLORS, COPY_SOURCE = 4, 0, 0x00CC0020


class DeviceMode(C.Structure):
    # Public DEVMODEW header through dmCopies. DocumentProperties owns the rest.
    _fields_ = [('device', W.WCHAR * 32), ('spec', W.WORD), ('driver', W.WORD), ('size', W.WORD),
                ('extra', W.WORD), ('fields', W.DWORD), ('orientation', C.c_short), ('paper', C.c_short),
                ('length', C.c_short), ('width', C.c_short), ('scale', C.c_short), ('copies', C.c_short)]


class DocInfo(C.Structure):
    _fields_ = [('size', C.c_int), ('title', W.LPCWSTR), ('output', W.LPCWSTR),
                ('datatype', W.LPCWSTR), ('flags', W.DWORD)]


class BitmapInfo(C.Structure):
    _fields_ = [('size', W.DWORD), ('width', W.LONG), ('height', W.LONG), ('planes', W.WORD),
                ('bits', W.WORD), ('compression', W.DWORD), ('image_size', W.DWORD),
                ('x_ppm', W.LONG), ('y_ppm', W.LONG), ('used', W.DWORD), ('important', W.DWORD)]


def api(library, name, result, *arguments):
    procedure = getattr(library, name)
    procedure.restype = result
    procedure.argtypes = arguments
    return procedure


def printer_context(name):
    spooler = C.WinDLL('winspool.drv')
    open_printer = api(spooler, 'OpenPrinterW', W.BOOL, W.LPWSTR, C.POINTER(W.HANDLE), C.c_void_p)
    close_printer = api(spooler, 'ClosePrinter', W.BOOL, W.HANDLE)
    properties = api(spooler, 'DocumentPropertiesW', W.LONG, W.HWND, W.HANDLE, W.LPWSTR,
                     C.c_void_p, C.c_void_p, W.DWORD)
    handle = W.HANDLE()
    require(open_printer(name, C.byref(handle), None), 'Windows could not open the selected printer.')
    try:
        size = properties(None, handle, name, None, None, 0)
        require(C.sizeof(DeviceMode) <= size <= 1_000_000, 'Windows could not read the printer settings.')
        settings = C.create_string_buffer(size)
        require(properties(None, handle, name, settings, None, DM_OUT_BUFFER) == 1,
                'Windows could not read the printer defaults.')
        mode = DeviceMode.from_buffer(settings)
        mode.fields = (mode.fields & ~(DM_PAPERLENGTH | DM_PAPERWIDTH)) | DM_ORIENTATION | DM_PAPERSIZE | DM_COPIES
        mode.orientation, mode.paper, mode.copies = PORTRAIT, A4, 1
        require(properties(None, handle, name, settings, settings, DM_IN_BUFFER | DM_OUT_BUFFER) == 1 and mode.paper == A4,
                'The selected printer could not configure A4 paper.')
        gdi = C.WinDLL('gdi32')
        create = api(gdi, 'CreateDCW', W.HDC, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, C.c_void_p)
        context = create('WINSPOOL', name, None, settings)
        require(context, 'Windows could not initialize the selected printer.')
        return gdi, context
    finally:
        close_printer(handle)


def print_windows(pdf, printer, pages, title, render_page):
    gdi, device = printer_context(printer.printerName())
    cap = api(gdi, 'GetDeviceCaps', C.c_int, W.HDC, C.c_int)
    start_doc = api(gdi, 'StartDocW', C.c_int, W.HDC, C.POINTER(DocInfo))
    start_page = api(gdi, 'StartPage', C.c_int, W.HDC)
    end_page = api(gdi, 'EndPage', C.c_int, W.HDC)
    end_doc = api(gdi, 'EndDoc', C.c_int, W.HDC)
    abort_doc = api(gdi, 'AbortDoc', C.c_int, W.HDC)
    delete = api(gdi, 'DeleteDC', W.BOOL, W.HDC)
    stretch_mode = api(gdi, 'SetStretchBltMode', C.c_int, W.HDC, C.c_int)
    draw = api(gdi, 'StretchDIBits', C.c_int, W.HDC, *([C.c_int] * 8), C.c_void_p,
               C.POINTER(BitmapInfo), W.UINT, W.DWORD)
    running = False
    try:
        width, height = cap(device, HORZRES), cap(device, VERTRES)
        dpi_x, dpi_y = cap(device, LOGPIXELSX), cap(device, LOGPIXELSY)
        require(min(width, height, dpi_x, dpi_y) > 0, 'The printer has no usable A4 page area.')
        info = DocInfo(C.sizeof(DocInfo), title, printer.outputFileName() or None, None, 0)
        require(start_doc(device, C.byref(info)) > 0, 'Windows could not start the print job.')
        running = True
        for page in pages:
            image = render_page(pdf, page, 300).convertToFormat(QImage.Format.Format_RGB32)
            aspect = image.width() * dpi_x / (image.height() * dpi_y)
            target_width = min(width, round(height * aspect))
            target_height = round(target_width / aspect)
            header = BitmapInfo(C.sizeof(BitmapInfo), image.width(), -image.height(), 1, 32)
            bits = C.c_char_p(bytes(image.constBits()))
            require(start_page(device) > 0, 'Windows could not start the next page.')
            stretch_mode(device, HALFTONE)
            require(draw(device, (width - target_width) // 2, (height - target_height) // 2, target_width, target_height,
                         0, 0, image.width(), image.height(), bits, C.byref(header), DIB_RGB_COLORS, COPY_SOURCE) > 0,
                    'Windows could not draw the archived invoice.')
            require(end_page(device) > 0, 'Windows could not finish the invoice page.')
        require(end_doc(device) > 0, 'Windows could not finish the print job.')
        running = False
    finally:
        if running:
            abort_doc(device)
        delete(device)

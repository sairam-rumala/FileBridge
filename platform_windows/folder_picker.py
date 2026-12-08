"""Use Windows' Common Item Dialog for native multi-folder selection.

The COM bridge owns only configuration, result extraction and reference cleanup.
Windows owns the browser, selection, keyboard handling and cancellation.
"""
import ctypes
import os
import uuid

HRESULT = ctypes.c_int32
UINT = ctypes.c_uint32
PTR = ctypes.c_void_p
GUID = ctypes.c_ubyte * 16
FOLDER_OPTIONS = 0x20 | 0x40 | 0x200 | 0x800  # PICKFOLDERS, FORCEFILESYSTEM, ALLOWMULTISELECT, PATHMUSTEXIST
CANCELLED = 0x800704C7
FILE_OPEN_DIALOG = 'dc1c5a9c-e88a-4dde-a5a1-60f82a20aef7'
I_FILE_OPEN_DIALOG = 'd57c7288-d4ad-4768-be02-9d969532d960'
I_SHELL_ITEM = '43826d1e-e718-42ee-bc55-a1e261c37bfe'


def _guid(value):
    return GUID.from_buffer_copy(uuid.UUID(value).bytes_le)


def _check(result):
    if result < 0:
        raise OSError(f'Windows folder selector failed (0x{result & 0xffffffff:08X}). Please try again.')


class _ComObject:
    def __init__(self, pointer):
        self.pointer = pointer

    def call(self, slot, types=(), *args):
        if not self.pointer.value:
            raise OSError('Windows returned an empty folder-selection result.')
        table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(PTR))).contents
        method = ctypes.WINFUNCTYPE(HRESULT, PTR, *types)(table[slot])
        return method(self.pointer, *args)

    def release(self):
        if self.pointer.value:
            self.call(2)  # IUnknown::Release
            self.pointer = PTR()


def _windows_api():
    if os.name != 'nt':
        raise OSError('Multiple-folder selection requires Windows.')
    ole = ctypes.WinDLL('ole32')
    ole.CoInitializeEx.argtypes = [PTR, UINT]
    ole.CoInitializeEx.restype = HRESULT
    ole.CoUninitialize.argtypes = []
    ole.CoUninitialize.restype = None
    ole.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), PTR, UINT, ctypes.POINTER(GUID), ctypes.POINTER(PTR)]
    ole.CoCreateInstance.restype = HRESULT
    ole.CoTaskMemFree.argtypes = [PTR]
    ole.CoTaskMemFree.restype = None
    shell = ctypes.WinDLL('shell32')
    shell.SHCreateItemFromParsingName.argtypes = [ctypes.c_wchar_p, PTR, ctypes.POINTER(GUID), ctypes.POINTER(PTR)]
    shell.SHCreateItemFromParsingName.restype = HRESULT
    return ole, shell


def _show_dialog(dialog, owner):
    return dialog.call(3, (PTR,), owner)  # IModalWindow::Show


def _read_paths(items, ole):
    """Read every IShellItemArray result or fail without returning a partial list."""
    count = UINT()
    _check(items.call(7, (ctypes.POINTER(UINT),), ctypes.byref(count)))  # GetCount
    paths = []
    for index in range(count.value):
        item = _ComObject(PTR())
        name = PTR()
        try:
            _check(items.call(8, (UINT, ctypes.POINTER(PTR)), index, ctypes.byref(item.pointer)))  # GetItemAt
            _check(item.call(5, (UINT, ctypes.POINTER(PTR)), 0x80058000, ctypes.byref(name)))  # GetDisplayName(SIGDN_FILESYSPATH)
            if not name.value:
                raise OSError('Windows could not read one of the selected folder paths.')
            paths.append(ctypes.wstring_at(name))
        finally:
            if name.value:
                ole.CoTaskMemFree(name)
            item.release()
    return paths


def select_folders(owner=0, start_directory=None):
    """Return all chosen filesystem folders; Cancel/Escape returns an empty list."""
    ole, shell = _windows_api()
    _check(ole.CoInitializeEx(None, 2 | 4))  # STA, disable legacy OLE1 DDE
    dialog, items, initial = (_ComObject(PTR()) for _ in range(3))
    try:
        _check(ole.CoCreateInstance(ctypes.byref(_guid(FILE_OPEN_DIALOG)), None, 1,
                                   ctypes.byref(_guid(I_FILE_OPEN_DIALOG)), ctypes.byref(dialog.pointer)))
        options = UINT()
        _check(dialog.call(10, (ctypes.POINTER(UINT),), ctypes.byref(options)))  # GetOptions
        _check(dialog.call(9, (UINT,), options.value | FOLDER_OPTIONS))  # SetOptions
        _check(dialog.call(17, (ctypes.c_wchar_p,), 'Select folders to send'))  # SetTitle
        _check(dialog.call(18, (ctypes.c_wchar_p,), 'Add folders'))  # SetOkButtonLabel
        if start_directory is not None:
            _check(shell.SHCreateItemFromParsingName(str(start_directory), None,
                   ctypes.byref(_guid(I_SHELL_ITEM)), ctypes.byref(initial.pointer)))
            _check(dialog.call(12, (PTR,), initial.pointer))  # SetFolder
        result = _show_dialog(dialog, owner)
        if result & 0xffffffff == CANCELLED:
            return []
        _check(result)
        _check(dialog.call(27, (ctypes.POINTER(PTR),), ctypes.byref(items.pointer)))  # GetResults
        return _read_paths(items, ole)
    finally:
        initial.release()
        items.release()
        dialog.release()
        ole.CoUninitialize()

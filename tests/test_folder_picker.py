"""Windows owns folder selection; FileBridge retains every returned root."""
import ctypes
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.manifests import build
from platform_windows import folder_picker as native
from ui.file_picker import FilePicker


def make_folders(tmp_path):
    roots = [tmp_path / name for name in ('Reports', 'Pictures Résumé', 'Notes')]
    for root in roots:
        root.mkdir()
        for number in range(10):
            (root / f'file-{number}.txt').write_text(f'{root.name}/{number}')
    return roots


@pytest.mark.parametrize('accept', [True, False])
def test_native_result_adds_all_folders_or_cancel_preserves_selection(qapp, tmp_path, monkeypatch, accept):
    roots = make_folders(tmp_path)
    existing = tmp_path / 'existing.txt'
    existing.write_text('keep this file')
    picker = FilePicker()
    picker.add([str(existing)])
    picker.folder_name.setText('Office Backup')
    def choose(owner):
        assert isinstance(owner, int) and owner != 0
        return [str(root) for root in roots[:2]] if accept else []
    monkeypatch.setattr('ui.file_picker.select_folders', choose)
    try:
        picker.folder()
        assert {Path(path) for path in picker.paths} == ({existing, *roots[:2]} if accept else {existing})
        assert picker.folder_name.text() == 'Office Backup'
        if accept:
            entries, sources = build(picker.paths)
            assert len(entries) == len(sources) == 21
            for root in roots[:2]:
                assert sum(entry['path'].startswith(root.name + '/') for entry in entries) == 10
    finally:
        picker.close(); picker.deleteLater(); qapp.processEvents()


def test_native_error_preserves_existing_selection(qapp, tmp_path, monkeypatch):
    roots = make_folders(tmp_path)
    picker = FilePicker()
    picker.add([str(roots[0])])
    errors = []
    def fail(**kwargs):
        raise OSError('Windows selector unavailable')
    monkeypatch.setattr('ui.file_picker.select_folders', fail)
    monkeypatch.setattr('ui.file_picker.QMessageBox.warning', lambda *args: errors.append(args[-1]))
    try:
        picker.folder()
        assert picker.paths == [str(roots[0])]
        assert 'Windows selector unavailable' in errors[0]
    finally:
        picker.close(); picker.deleteLater(); qapp.processEvents()


def test_disappearing_native_selection_is_reported_not_silently_omitted(qapp, tmp_path, monkeypatch):
    roots = make_folders(tmp_path)
    picker = FilePicker()
    def choose_then_disconnect(**kwargs):
        for child in roots[1].iterdir():
            child.unlink()
        roots[1].rmdir()
        return [str(root) for root in roots[:2]]
    monkeypatch.setattr('ui.file_picker.select_folders', choose_then_disconnect)
    try:
        picker.folder()
        assert {Path(path) for path in picker.paths} == set(roots[:2])
        with pytest.raises(OSError) as error:
            build(picker.paths)
        assert str(roots[1]) in str(error.value)
    finally:
        picker.close(); picker.deleteLater(); qapp.processEvents()


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows Common Item Dialog')
def test_real_windows_dialog_enables_folders_multiselect_and_returns_cancel(qapp, tmp_path, monkeypatch):
    seen = []
    def cancel(dialog, owner):
        options = native.UINT()
        native._check(dialog.call(10, (ctypes.POINTER(native.UINT),), ctypes.byref(options)))
        assert options.value & native.FOLDER_OPTIONS == native.FOLDER_OPTIONS
        seen.append(owner)
        return ctypes.c_int32(native.CANCELLED).value
    monkeypatch.setattr(native, '_show_dialog', cancel)
    assert native.select_folders(owner=0, start_directory=tmp_path) == []
    assert seen == [0]


@pytest.mark.skipif(os.name != 'nt', reason='Native Windows Shell result arrays')
def test_real_shell_multi_result_array_returns_all_unicode_folder_paths(qapp, tmp_path):
    roots = make_folders(tmp_path)[:2]
    ole, shell = native._windows_api()
    native._check(ole.CoInitializeEx(None, 2))
    array = native._ComObject(native.PTR())
    identifiers = (native.PTR * len(roots))()
    shell.SHParseDisplayName.argtypes = [ctypes.c_wchar_p, native.PTR, ctypes.POINTER(native.PTR), native.UINT, ctypes.POINTER(native.UINT)]
    shell.SHParseDisplayName.restype = native.HRESULT
    shell.SHCreateShellItemArrayFromIDLists.argtypes = [native.UINT, ctypes.POINTER(native.PTR), ctypes.POINTER(native.PTR)]
    shell.SHCreateShellItemArrayFromIDLists.restype = native.HRESULT
    try:
        for number, root in enumerate(roots):
            identifier = native.PTR()
            native._check(shell.SHParseDisplayName(str(root), None, ctypes.byref(identifier), 0, None))
            identifiers[number] = identifier
        native._check(shell.SHCreateShellItemArrayFromIDLists(len(roots), identifiers, ctypes.byref(array.pointer)))
        assert [Path(path) for path in native._read_paths(array, ole)] == roots
    finally:
        array.release()
        for identifier in identifiers:
            if identifier:
                ole.CoTaskMemFree(identifier)
        ole.CoUninitialize()


def test_result_extraction_failure_releases_items_without_returning_partial_paths(monkeypatch):
    released, freed, buffers = [], [], []
    class Item:
        def __init__(self, pointer):
            self.pointer = pointer
        def call(self, slot, types, flag, output):
            if self.pointer.value == 11:
                return -2147467259
            value = ctypes.create_unicode_buffer('C:\\Reports')
            buffers.append(value)
            ctypes.cast(output, ctypes.POINTER(native.PTR))[0] = ctypes.cast(value, native.PTR)
            return 0
        def release(self):
            released.append(self.pointer.value)
    class Items:
        def call(self, slot, types, *args):
            if slot == 7:
                ctypes.cast(args[0], ctypes.POINTER(native.UINT))[0] = 2
            else:
                ctypes.cast(args[1], ctypes.POINTER(native.PTR))[0] = 10 + args[0]
            return 0
    monkeypatch.setattr(native, '_ComObject', Item)
    with pytest.raises(OSError, match='folder selector failed'):
        native._read_paths(Items(), SimpleNamespace(CoTaskMemFree=lambda value:freed.append(value.value)))
    assert released == [10, 11] and len(freed) == 1

"""Navigation remains responsive during history I/O and large-table updates."""
import threading
import time
from types import SimpleNamespace

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QMessageBox

from ui.history_view import HistoryView
from storage.history_manager import HistoryManager
from storage.settings_manager import SettingsManager


def wait(qapp, condition):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        qapp.processEvents()
        if condition():return
        time.sleep(.005)
    raise AssertionError('History did not finish updating')


def rows(count):
    return [dict(id=str(i),files=[f'Folder/file-{i}.txt'],total=1050000,
                 peer='Office PC',direction='sent',status='Completed') for i in range(count)]


def test_slow_history_reads_do_not_block_qt_and_coalesce_requests(qapp):
    entered, release = threading.Event(), threading.Event()
    calls=[]
    def read():
        calls.append(threading.get_ident());entered.set();release.wait(4);return rows(2)
    view=HistoryView()
    try:
        view.refresh(SimpleNamespace(read=read))
        assert entered.wait(1)
        for _ in range(5):view.refresh(view._history)
        tick=[];QTimer.singleShot(0,lambda:tick.append(True));qapp.processEvents()
        assert tick and len(calls)==1 and calls[0]!=threading.get_ident()
        release.set();wait(qapp,lambda:view._previous is not None)
        assert view.table.item(0,0).data(Qt.UserRole)=='1'
        assert view.table.item(0,3).text()=='1.1 MB'
    finally:release.set();view.close()


def test_large_history_is_batched_and_unchanged_rows_preserve_selection(qapp):
    view=HistoryView();records=rows(1000);ticks=[]
    timer=QTimer();timer.timeout.connect(lambda:ticks.append(view._render_index));timer.start(0)
    try:
        view.refresh(SimpleNamespace(read=lambda:records))
        wait(qapp,lambda:view._previous is not None)
        assert any(0<index<1000 for index in ticks)
        view.table.setCurrentCell(5,0);selected=view.table.currentItem()
        view.refresh(view._history);wait(qapp,lambda:not view._loading)
        assert view.table.currentItem() is selected
        assert view.record_count==1000
    finally:timer.stop();view.close()


def test_failed_history_load_can_retry(qapp):
    view=HistoryView()
    try:
        def failed():raise OSError('test disk error')
        view.refresh(SimpleNamespace(read=failed));wait(qapp,lambda:not view._loading)
        assert 'Could not load' in view.summary.text()
        view.refresh(SimpleNamespace(read=lambda:[]));wait(qapp,lambda:view._previous==[])
        assert view.summary.text()=='No transfer history yet.'
    finally:view.close()


def test_clearing_history_cannot_restore_a_stale_background_result(qapp,monkeypatch):
    view=HistoryView();entered,release=threading.Event(),threading.Event();records=rows(2)
    def read():
        snapshot=list(records);entered.set();release.wait(4);return snapshot
    history=SimpleNamespace(read=read,update=lambda _:records.clear())
    monkeypatch.setattr(QMessageBox,'question',lambda *_:QMessageBox.Yes)
    try:
        view.refresh(history);assert entered.wait(1)
        view.clear_history();release.set()
        wait(qapp,lambda:view._previous==[] and not view._loading)
        assert view.table.rowCount()==0
    finally:release.set();view.close()


def test_history_lock_does_not_block_unrelated_settings(tmp_path):
    history=HistoryManager(tmp_path);settings=SettingsManager(tmp_path)
    entered,release,done=threading.Event(),threading.Event(),threading.Event()
    def hold():
        with history._lock:entered.set();release.wait(3)
    worker=threading.Thread(target=hold);worker.start();assert entered.wait(1)
    reader=threading.Thread(target=lambda:(settings.read(),done.set()));reader.start()
    try:assert done.wait(1)
    finally:release.set();worker.join(4);reader.join(4)
    assert HistoryManager(tmp_path)._lock is history._lock


def test_slow_clear_reports_busy_and_does_not_block_buttons(qapp,monkeypatch):
    view=HistoryView();entered,release=threading.Event(),threading.Event();records=rows(3);calls=[]
    def update(_):
        calls.append(True);entered.set();release.wait(4);records.clear()
    history=SimpleNamespace(read=lambda:list(records),update=update)
    monkeypatch.setattr(QMessageBox,'question',lambda *_:QMessageBox.Yes)
    try:
        view.refresh(history);wait(qapp,lambda:view._previous is not None)
        view.clear_history();assert entered.wait(1)
        assert view.clear_button.text()=='Clearing…' and not view.clear_button.isEnabled()
        tick=[];QTimer.singleShot(0,lambda:tick.append(True));qapp.processEvents()
        view.clear_history();assert tick and len(calls)==1
        release.set();wait(qapp,lambda:not view._clearing and view._previous==[])
    finally:release.set();view.close()

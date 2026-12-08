"""Cancel acknowledges the click immediately and interrupts preparation/waits."""
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer

from app.lifecycle import Application
from core import folder_archive
from ui.transfer_queue import TransferQueue


def test_cancel_feedback_survives_queued_progress_without_blocking(qapp):
    entered,release=threading.Event(),threading.Event();calls=[]
    def cancel(ident):calls.append(ident);entered.set();release.wait(4)
    queue=TransferQueue(SimpleNamespace(transfers=SimpleNamespace(cancel=cancel)))
    state=dict(id='transfer',status='Transferring',direction='sent',peer='Receiver',files=['one'],bytes=1,total=10)
    try:
        queue.update_transfer(state);queue.cancel('transfer');assert entered.wait(1)
        card=queue.widgets['transfer']
        assert card.status.text()=='Cancelling…' and not card.cancel.isEnabled()
        queue.update_transfer(dict(state,bytes=5));queue.cancel('transfer')
        tick=[];QTimer.singleShot(0,lambda:tick.append(True));qapp.processEvents()
        assert tick and calls==['transfer'] and card.status.text()=='Cancelling…'
        queue.update_transfer(dict(state,status='Cancelled'))
        assert card.status.text()=='Cancelled' and not queue._cancelling
    finally:release.set();queue.close()


def test_cancelling_plain_file_hashing_stops_before_next_chunk(tmp_path,monkeypatch):
    from core import integrity
    path=tmp_path/'large.bin';path.write_bytes(b'x'*(256*1024*3));stop=threading.Event()
    original=integrity.hashlib.sha256
    class Digest:
        def __init__(self):self.value=original()
        def update(self,data):self.value.update(data);stop.set()
        def hexdigest(self):return self.value.hexdigest()
    monkeypatch.setattr(integrity.hashlib,'sha256',Digest)
    with pytest.raises(InterruptedError):
        with folder_archive.prepare([path],stop):pytest.fail('Cancelled hashing must not prepare a payload')


def test_cancel_interrupts_pending_pairing_request():
    stop=threading.Event();entered=threading.Event();requests=[];errors=[]
    def emit(request):requests.append(request);entered.set()
    app=SimpleNamespace(pending=[],events=SimpleNamespace(request=SimpleNamespace(emit=emit)))
    def work():
        try:Application.ask(app,'pair',cancelled=stop)
        except Exception as error:errors.append(error)
    thread=threading.Thread(target=work);thread.start()
    try:
        assert entered.wait(1);stop.set();thread.join(2)
        assert not thread.is_alive() and isinstance(errors[0],InterruptedError)
        assert requests[0]['expired'] and not app.pending
    finally:stop.set();thread.join(2)


def test_cancel_can_arrive_before_outgoing_worker_starts(monkeypatch):
    from core import transfer_manager
    manager=transfer_manager.TransferManager.__new__(transfer_manager.TransferManager)
    manager.lock=threading.RLock();manager.active={};manager.slots=threading.BoundedSemaphore(4)
    class Deferred:
        def __init__(self,**kwargs):pass
        def start(self):pass
    monkeypatch.setattr(transfer_manager.threading,'Thread',Deferred)
    ident=manager.send(dict(ip='127.0.0.1'),['file'])
    manager.cancel(ident)
    assert manager.active[ident][0].is_set()

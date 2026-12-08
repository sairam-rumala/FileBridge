import time
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtTest import QTest

from app.events import Events
from core.peer_manager import PeerManager
from core.security import Identity
from core.transfer_manager import TransferManager
from storage.device_manager import DeviceManager
from storage.history_manager import HistoryManager
from storage.settings_manager import SettingsManager
from ui.main_window import MainWindow
from ui.transfer_notifications import move_received_folder


def test_real_tls_transfer_opens_receiver_completion_dialog(qapp,tmp_path):
    managers=[];window=None
    try:
        histories=[];settings_list=[];identities=[];events=Events()
        for index in range(2):
            root=tmp_path/str(index)
            settings=SettingsManager(root)
            settings.update(lambda values:values.update(download=str(root/"received")))
            history=HistoryManager(root);identity=Identity(root,settings.read()["device_id"])
            histories.append(history);settings_list.append(settings);identities.append(identity)
            managers.append(TransferManager(identity,settings,DeviceManager(root),history,lambda *args:True,lambda *args:True,events.transfer.emit if index==1 else lambda state:None,port=0))
        fake=SimpleNamespace(events=events,settings=settings_list[1],history=histories[1],identity=identities[1],peers=PeerManager(),status="Test services ready",transfers=managers[1],browser=SimpleNamespace(sessions={},port=48733,snapshot=lambda:dict(running=False,state="stopped",message="Browser disabled for transfer test"),share_active=lambda token:False),start=lambda:None,close=lambda:None)
        window=MainWindow(fake)
        source=tmp_path/"report.bin";source.write_bytes(b"verified data\x00"*4000)
        managers[0].send({"ip":"127.0.0.1","port":managers[1].port},[source])
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            qapp.processEvents();QTest.qWait(10)
            if window.transfer_notifications.dialogs and histories[0].read():break
        assert histories[0].read()[-1]["status"]=="Completed"
        received=histories[1].read()[-1]
        assert received["status"]=="Completed"
        assert Path(received["saved_path"],"report.bin").read_bytes()==source.read_bytes()
        assert len(window.transfer_notifications.dialogs)==1
        dialog=next(iter(window.transfer_notifications.dialogs.values()))
        assert dialog.path==received["saved_path"] and dialog.isVisible()
        events.transfer.emit(dict(received))
        qapp.processEvents();assert len(window.transfer_notifications.dialogs)==1
    finally:
        if window:
            for dialog in list(window.transfer_notifications.dialogs.values()):dialog.close()
            window.close()
        for manager in managers:manager.close()


def test_move_preserves_existing_folder_and_updates_copy(tmp_path):
    source=tmp_path/"LANShare-abc";source.mkdir();(source/"file.dat").write_bytes(b"data")
    destination=tmp_path/"destination";destination.mkdir()
    existing=destination/source.name;existing.mkdir();(existing/"keep").write_text("original")
    path,warning=move_received_folder(source,destination)
    assert not source.exists() and Path(path,"file.dat").read_bytes()==b"data"
    assert (existing/"keep").read_text()=="original"


def test_failed_copy_keeps_original(tmp_path,monkeypatch):
    import shutil
    source=tmp_path/"source";source.mkdir();(source/"file").write_text("safe")
    destination=tmp_path/"target";destination.mkdir()
    def fail(*args,**kwargs):raise OSError("Disk full")
    monkeypatch.setattr(shutil,"copytree",fail)
    import pytest
    with pytest.raises(OSError):move_received_folder(source,destination)
    assert (source/"file").read_text()=="safe"
    assert not list(destination.glob('.lanshare-moving-*'))

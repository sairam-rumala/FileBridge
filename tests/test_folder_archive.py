"""Folder-only ZIP transport preserves data, raw-file behavior and cleanup."""
import hashlib
import io
import socket
import stat
import struct
import threading
import time
import zipfile
from types import SimpleNamespace
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from core import folder_archive as folders, protocol
from core.integrity import sha256
from core.receiver import receive_files
from core.sender import send_files


def sources(tmp_path, count=10):
    roots = [tmp_path/'first'/'Reports', tmp_path/'second'/'Reports']
    for number, root in enumerate(roots):
        (root/'nested').mkdir(parents=True)
        for index in range(count):
            parent = root if index < 6 else root/'nested'
            name = '.hidden.txt' if index == 0 else f'file-{index}-résumé.txt'
            (parent/name).write_bytes(b'' if index == 1 else f'{number}/{index}'.encode()*32)
    return roots


def roundtrip(entries, paths, archive, destination, *, name='Office Backup',
              approve=lambda _:True, sender_progress=lambda _:None, receiver_phase=lambda *_:None,
              receiver_cancel=None, disconnect_unpack=False):
    a,b = socket.socketpair()
    a.settimeout(10);b.settimeout(10)
    receiver_cancel = receiver_cancel or threading.Event()
    errors, result, phases = [], {}, []
    def phase(status, count, total):
        receiver_phase(status,count,total)
        if disconnect_unpack:
            a.shutdown(socket.SHUT_RDWR)
    def receive():
        try:
            result['offer']=protocol.receive(b,{'OFFER'})
            result['target']=receive_files(b,result['offer'],destination,approve,receiver_cancel,lambda _:None,phase=phase)
        except Exception as error:
            errors.append(error)
        finally:
            b.close()
    worker=threading.Thread(target=receive)
    worker.start()
    error=None
    try:
        result['completed']=send_files(a,entries,paths,threading.Event(),sender_progress,
            folder_name=name,folder_archive=archive,phase=lambda *args:phases.append(args))
    except Exception as failure:
        error=failure
    finally:
        a.close();worker.join(12)
    assert not worker.is_alive()
    return result,error,errors,phases


def assert_not_published(destination):
    assert not destination.exists() or list(destination.iterdir()) == []


def test_folder_archive_reads_sources_once_preserves_all_20_files_and_cleans_up(tmp_path, monkeypatch):
    roots=sources(tmp_path)
    originals={path for root in roots for path in root.rglob('*') if path.is_file()}
    opened=Counter()
    original_open=Path.open
    def counted(path,*args,**kwargs):
        if path in originals:opened[path]+=1
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',counted)
    with folders.prepare(roots,threading.Event()) as (entries,paths,archive):
        archive_path=archive.path
        assert archive and len(entries)==20
        assert all(opened[path]==1 for path in originals)
        assert archive.digest==sha256(archive.path)
        assert archive.size==archive.path.stat().st_size
        with zipfile.ZipFile(archive.path) as zipped:
            assert set(zipped.namelist())=={item['path'] for item in entries}
            assert all(item.compress_type==zipfile.ZIP_STORED for item in zipped.infolist())
        result,error,failures,phases=roundtrip(entries,paths,archive,tmp_path/'received')
        assert error is None and not failures
        target=result['target']
        assert target.name=='Office Backup'
        assert len([path for path in target.rglob('*') if path.is_file()])==20
        for item,path in zip(entries,paths):
            assert (target/item['path']).read_bytes()==path.read_bytes()
        assert phases and phases[-1][0]=='Unpacking folders'
        assert result['completed']['folder_name']=='Office Backup'
        assert list((tmp_path/'received').iterdir())==[target]
    assert not archive_path.exists()
    assert all(path.exists() for path in originals)


def test_many_folder_files_use_one_archive_acknowledgement_pair(tmp_path, monkeypatch):
    controls=[]
    original=protocol.send
    def count(sock,kind,**values):
        controls.append(kind)
        return original(sock,kind,**values)
    monkeypatch.setattr(protocol,'send',count)
    with folders.prepare(sources(tmp_path),threading.Event()) as (entries,paths,archive):
        result,error,failures,_=roundtrip(entries,paths,archive,tmp_path/'received')
    assert error is None and not failures, (error, failures)
    assert controls.count('ACK')==2
    assert result['offer']['folder_archive']['format']==folders.FORMAT
    assert len(result['offer']['files'])==20


def test_mixed_selection_archives_only_folders_and_sends_loose_zip_as_raw_file(tmp_path, monkeypatch):
    roots=sources(tmp_path)
    loose=tmp_path/'already-zipped.zip'
    with zipfile.ZipFile(loose,'w') as zipped:zipped.writestr('keep-inside.txt','original ZIP')
    original_zip=loose.read_bytes()
    controls=[];original=protocol.send
    def count(sock,kind,**values):
        controls.append(kind);return original(sock,kind,**values)
    monkeypatch.setattr(protocol,'send',count)
    with folders.prepare([*roots,loose],threading.Event()) as (entries,paths,archive):
        with zipfile.ZipFile(archive.path) as zipped:
            assert all('/' in name for name in zipped.namelist())
            assert loose.name not in zipped.namelist()
        result,error,failures,_=roundtrip(entries,paths,archive,tmp_path/'received')
        assert error is None and not failures
        assert (result['target']/loose.name).read_bytes()==original_zip
        assert not (result['target']/'keep-inside.txt').exists()
        assert controls.count('ACK')==4


def test_file_only_selection_never_creates_or_extracts_an_archive(tmp_path, monkeypatch):
    files=[tmp_path/'one.txt',tmp_path/'two.zip']
    for path in files:path.write_bytes(b'raw bytes, even for a .zip file')
    def forbidden(*args,**kwargs):pytest.fail('Individual file transfers must not use ZIP processing')
    monkeypatch.setattr(folders.zipfile,'ZipFile',forbidden)
    with folders.prepare(files,threading.Event()) as (entries,paths,archive):
        assert archive is None
        result,error,failures,phases=roundtrip(entries,paths,archive,tmp_path/'received',name=None)
    assert error is None and not failures and not phases
    assert 'folder_archive' not in result['offer']
    for path in files:assert (result['target']/path.name).read_bytes()==path.read_bytes()


def test_zip64_directory_and_offsets_are_supported(tmp_path, monkeypatch):
    monkeypatch.setattr(zipfile,'ZIP64_LIMIT',1024)
    with folders.prepare(sources(tmp_path),threading.Event()) as (entries,paths,archive):
        assert b'PK\x06\x06' in archive.path.read_bytes()
        result,error,failures,_=roundtrip(entries,paths,archive,tmp_path/'received')
        assert error is None and not failures
        assert len(list(result['target'].rglob('*.txt')))==20


def test_cancellation_while_packaging_removes_the_temporary_archive(tmp_path,monkeypatch):
    roots=sources(tmp_path)
    stop=threading.Event();created=[]
    original=folders.tempfile.TemporaryDirectory
    def temporary(*args,**kwargs):
        value=original(*args,**kwargs);created.append(Path(value.name));return value
    monkeypatch.setattr(folders.tempfile,'TemporaryDirectory',temporary)
    def phase(status,count,total,listing):
        if count:stop.set()
    with pytest.raises(InterruptedError):
        with folders.prepare(roots,stop,phase):pytest.fail('Cancelled preparation must not produce a payload')
    assert created and all(not path.exists() for path in created)


def test_source_added_while_packaging_aborts_and_removes_archive(tmp_path,monkeypatch):
    roots=sources(tmp_path);created=[]
    original=folders.tempfile.TemporaryDirectory
    def temporary(*args,**kwargs):
        value=original(*args,**kwargs);created.append(Path(value.name));return value
    monkeypatch.setattr(folders.tempfile,'TemporaryDirectory',temporary)
    def phase(status,count,total,listing):
        if count:(roots[0]/'added-during-packaging.txt').write_text('new source')
    with pytest.raises(ValueError,match='changed'):
        with folders.prepare(roots,threading.Event(),phase):pytest.fail('Changed inventory must fail')
    assert created and all(not path.exists() for path in created)


@pytest.mark.parametrize('side',['sender','receiver'])
def test_insufficient_disk_space_fails_before_transfer_and_publishes_nothing(tmp_path,monkeypatch,side):
    roots=sources(tmp_path);destination=tmp_path/'received'
    if side=='sender':
        monkeypatch.setattr(folders.shutil,'disk_usage',lambda _:SimpleNamespace(free=0))
        with pytest.raises(OSError,match='disk space'):
            with folders.prepare(roots,threading.Event()):pytest.fail('No space to package')
    else:
        with folders.prepare(roots,threading.Event()) as (entries,paths,archive):
            monkeypatch.setattr(folders.shutil,'disk_usage',lambda _:SimpleNamespace(free=0))
            result,error,failures,_=roundtrip(entries,paths,archive,destination)
            assert isinstance(error,RuntimeError) and 'Not enough space' in str(error)
            assert failures and 'target' not in result
    assert_not_published(destination)


@pytest.mark.parametrize('failure',['decline','cancel-unpack','disconnect-unpack','source-changed'])
def test_failed_folder_transfer_publishes_nothing_and_cleans_temporary_files(tmp_path,failure):
    roots=sources(tmp_path)
    destination=tmp_path/'received'
    stop=threading.Event()
    with folders.prepare(roots,threading.Event()) as (entries,paths,archive):
        archive_path=archive.path
        def phase(status,count,total):
            if failure=='cancel-unpack' and count:stop.set()
        def approval(_):
            if failure=='source-changed':(roots[0]/'added.txt').write_text('new source')
            return failure!='decline'
        result,error,failures,_=roundtrip(entries,paths,archive,destination,approve=approval,
            receiver_phase=phase,receiver_cancel=stop,disconnect_unpack=failure=='disconnect-unpack')
        assert error is not None and failures and 'target' not in result
        assert_not_published(destination)
    assert not archive_path.exists()


def test_archive_corruption_is_detected_before_unpacking(tmp_path,monkeypatch):
    original=protocol.send_chunk;tampered=[False]
    def corrupt(sock,data):
        if not tampered[0]:
            tampered[0]=True;data=bytes([data[0]^1])+data[1:]
        return original(sock,data)
    monkeypatch.setattr(protocol,'send_chunk',corrupt)
    with folders.prepare(sources(tmp_path),threading.Event()) as (entries,paths,archive):
        result,error,failures,_=roundtrip(entries,paths,archive,tmp_path/'received')
    assert error is not None and failures
    assert any('SHA-256' in str(failure) for failure in failures)
    assert_not_published(tmp_path/'received')


@pytest.mark.parametrize('change',['missing','extra','duplicate','escape','symlink','compressed','file-hash'])
def test_unsafe_incomplete_or_modified_archive_never_publishes(tmp_path,change):
    with folders.prepare(sources(tmp_path),threading.Event()) as (entries,paths,archive):
        contents=[(item['path'],source.read_bytes()) for item,source in zip(entries,paths)]
        if change=='missing':contents.pop()
        if change=='extra':contents.append(('Reports/unexpected.txt',b'extra'))
        if change=='duplicate':contents[-1]=contents[0]
        if change=='escape':contents[0]=('../escape.txt',contents[0][1])
        if change=='file-hash':contents[0]=(contents[0][0],b'x'*len(contents[0][1]))
        with zipfile.ZipFile(archive.path,'w',compression=zipfile.ZIP_DEFLATED if change=='compressed' else zipfile.ZIP_STORED) as zipped:
            for index,(name,data) in enumerate(contents):
                if change=='symlink' and index==0:
                    info=zipfile.ZipInfo(name);info.external_attr=(stat.S_IFLNK|0o777)<<16
                    zipped.writestr(info,data)
                else:zipped.writestr(name,data)
        modified=replace(archive,size=archive.path.stat().st_size,digest=sha256(archive.path))
        result,error,failures,_=roundtrip(entries,paths,modified,tmp_path/'received')
    assert error is not None and failures and 'target' not in result
    assert_not_published(tmp_path/'received')
    assert not (tmp_path/'escape.txt').exists()


def test_oversized_central_directory_is_rejected_before_zipfile_allocates_it(tmp_path,monkeypatch):
    with folders.prepare(sources(tmp_path),threading.Event()) as (entries,paths,archive):
        data=bytearray(archive.path.read_bytes())
        struct.pack_into('<I',data,len(data)-22+12,0x40000000)
        archive.path.write_bytes(data)
        modified=replace(archive,digest=sha256(archive.path))
        monkeypatch.setattr(folders.zipfile,'ZipFile',lambda *args,**kwargs:pytest.fail('Directory must be bounded before ZipFile parsing'))
        result,error,failures,_=roundtrip(entries,paths,modified,tmp_path/'received')
    assert error is not None and failures
    assert_not_published(tmp_path/'received')


def test_old_receiver_cannot_mistake_archive_bytes_for_an_individual_file(tmp_path):
    with folders.prepare(sources(tmp_path),threading.Event()) as (entries,paths,archive):
        a,b=socket.socketpair();a.settimeout(5);b.settimeout(5);received=[]
        def legacy():
            with b:
                received.append(protocol.receive(b,{'OFFER'}));protocol.send(b,'ACCEPT')
                received.append(b.recv(1))
        worker=threading.Thread(target=legacy);worker.start()
        try:
            with a,pytest.raises(RuntimeError,match='Update FileBridge'):
                send_files(a,entries,paths,threading.Event(),lambda _:None,folder_archive=archive)
        finally:worker.join(6)
        assert not worker.is_alive() and received[-1]==b''


def test_receiver_extraction_progress_keeps_the_sender_waiting_until_complete():
    a,b=socket.socketpair();a.settimeout(2);b.settimeout(2);phases=[]
    def receiver():
        with b:
            for count in range(5):
                protocol.send(b,'PROGRESS',phase='Unpacking folders',bytes=count,total=5)
                time.sleep(.5)
            protocol.send(b,'COMPLETE',folder_name='Finished')
    worker=threading.Thread(target=receiver);worker.start()
    try:
        with a:
            result=folders.wait_complete(a,[dict(path='Folder/file',size=5)],threading.Event(),lambda *args:phases.append(args))
        assert result['folder_name']=='Finished' and len(phases)==5
    finally:worker.join(4)

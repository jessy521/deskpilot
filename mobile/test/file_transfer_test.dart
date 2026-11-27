import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';

import 'package:cryptography/cryptography.dart';
import 'package:deskpilot/features/chat/file_transfer.dart';
import 'package:flutter_test/flutter_test.dart';

String hex(List<int> b) => b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();

/// A laptop that speaks the same protocol as desktop transfer.py, enough to test the phone's side.
class FakeLaptop {
  late FileTransfers phone;
  final Directory dir;
  int maxInFlight = 0;
  bool corrupt = false;
  int? loseOnce; // this chunk from the phone is lost on the way, the first time
  final _rx = BytesBuilder();
  int _inFlight = 0, _next = 0;
  FakeLaptop(this.dir);

  // phone → laptop (asynchronously, like a network)
  void fromPhone(String type, Map<String, dynamic> p) => scheduleMicrotask(() => _handle(type, p));

  Future<void> _handle(String type, Map<String, dynamic> p) async {
    final id = p['id'] as String;
    switch (type) {
      case 'file.offer':
        _rx.clear();
        _next = 0;
        phone.handle('file.accept', {'id': id});
      case 'file.chunk':
        final seq = p['seq'] as int;
        if (seq == loseOnce) {
          loseOnce = null;
          return;
        }
        if (seq != _next) {
          phone.handle('file.ack', {'id': id, 'seq': _next - 1}); // like transfer.py: ack what it has, in order
          return;
        }
        _next++;
        _inFlight++;
        maxInFlight = max(maxInFlight, _inFlight);
        _rx.add(base64Decode(p['data'] as String));
        await Future<void>.delayed(const Duration(milliseconds: 1)); // the ack takes a moment
        _inFlight--;
        phone.handle('file.ack', {'id': id, 'seq': p['seq']});
      case 'file.done':
        final bytes = _rx.takeBytes();
        final ok = hex((await Sha256().hash(bytes)).bytes) == p['sha256'];
        await File('${dir.path}/got.bin').writeAsBytes(bytes);
        phone.handle(ok ? 'file.saved' : 'file.failed',
            {'id': id, if (ok) 'path': '~/Downloads/Lapwing/got.bin', if (!ok) 'error': 'damaged'});
      case 'file.accept' || 'file.ack' || 'file.saved' || 'file.failed':
        _toPhoneEvents.add((type, p));
    }
  }

  final _toPhoneEvents = <(String, Map<String, dynamic>)>[];

  /// laptop → phone: offer, then send chunks as the phone acks.
  Future<String> sendToPhone(List<int> data, String name) async {
    const id = 'dl1';
    phone.handle('file.offer', {'id': id, 'name': name, 'size': data.length});
    await _waitFor('file.accept');
    for (var off = 0, seq = 0; off < data.length; off += FileTransfers.chunk, seq++) {
      var part = data.sublist(off, min(off + FileTransfers.chunk, data.length));
      if (corrupt && seq == 1) part = [...part]..[10] ^= 0xff;
      phone.handle('file.chunk', {'id': id, 'seq': seq, 'data': base64Encode(part)});
    }
    phone.handle('file.done', {'id': id, 'sha256': hex((await Sha256().hash(data)).bytes)});
    final ev = await _waitFor('file.saved', orType: 'file.failed');
    return ev;
  }

  Future<String> _waitFor(String type, {String? orType}) async {
    for (var i = 0; i < 500; i++) {
      final hit = _toPhoneEvents.where((e) => e.$1 == type || e.$1 == orType).toList();
      if (hit.isNotEmpty) {
        _toPhoneEvents.remove(hit.first);
        return hit.first.$1;
      }
      await Future<void>.delayed(const Duration(milliseconds: 2));
    }
    throw TimeoutException('no $type');
  }
}

void main() {
  late Directory tmp;
  late FakeLaptop laptop;
  late List<FileItem> items;

  setUp(() async {
    tmp = await Directory.systemTemp.createTemp('lapwing_ft');
    laptop = FakeLaptop(tmp);
    items = [];
    laptop.phone = FileTransfers(
      send: laptop.fromPhone,
      onNew: items.add,
      changed: () {},
      storage: () async => tmp,
    );
  });
  tearDown(() => tmp.delete(recursive: true));

  test('a file from the phone reaches the laptop whole, never more than the window in flight', () async {
    final data = List<int>.generate(FileTransfers.chunk * 5 + 77, (i) => (i * 31) % 251);
    final src = File('${tmp.path}/photo.jpg')..writeAsBytesSync(data);
    await laptop.phone.sendFile(src.path, 'photo.jpg');
    expect(items.single.state, FileState.done, reason: items.single.error);
    expect(items.single.where, '~/Downloads/Lapwing/got.bin');
    expect(File('${tmp.path}/got.bin').readAsBytesSync(), data);
    expect(laptop.maxInFlight, lessThanOrEqualTo(FileTransfers.window));
  });

  test('a file from the laptop is saved on the phone and confirmed', () async {
    final data = List<int>.generate(FileTransfers.chunk * 2 + 5, (i) => i % 256);
    expect(await laptop.sendToPhone(data, 'report.pdf'), 'file.saved');
    final item = items.single;
    expect(item.state, FileState.done);
    expect(File(item.where!).readAsBytesSync(), data);
    expect(Directory('${tmp.path}/Received').listSync().map((e) => e.path.split('/').last), ['report.pdf']);
  });

  test('a damaged file from the laptop is discarded', () async {
    laptop.corrupt = true;
    final data = List<int>.generate(FileTransfers.chunk * 2 + 5, (i) => i % 256);
    expect(await laptop.sendToPhone(data, 'x.bin'), 'file.failed');
    expect(items.single.state, FileState.failed);
    expect(Directory('${tmp.path}/Received').listSync(), isEmpty);
  });

  test('too big is refused before anything is sent', () async {
    final sent = <String>[];
    final ft = FileTransfers(send: (t, _) => sent.add(t), onNew: items.add, changed: () {});
    final f = File('${tmp.path}/empty.bin')..writeAsBytesSync([]);
    await ft.sendFile(f.path, 'empty.bin');
    expect(sent, isEmpty);
    expect(items.single.state, FileState.failed);
  });

  test('a chunk lost on the way is sent again', () async {
    FileTransfers.resendAfter = const Duration(milliseconds: 50);
    addTearDown(() => FileTransfers.resendAfter = const Duration(seconds: 10));
    laptop.loseOnce = 2;
    final data = List<int>.generate(FileTransfers.chunk * 6 + 3, (i) => (i * 7) % 253);
    final src = File('${tmp.path}/clip.mov')..writeAsBytesSync(data);
    await laptop.phone.sendFile(src.path, 'clip.mov');
    expect(items.single.state, FileState.done, reason: items.single.error);
    expect(File('${tmp.path}/got.bin').readAsBytesSync(), data);
    expect(laptop.loseOnce, isNull);
  });

  test('a resent chunk the phone already has is acked, not stored twice', () async {
    final data = List<int>.generate(FileTransfers.chunk * 2 + 5, (i) => i % 256);
    final sent = <(String, Map<String, dynamic>)>[];
    final ft = FileTransfers(send: (t, p) => sent.add((t, p)), onNew: items.add, changed: () {}, storage: () async => tmp);
    ft.handle('file.offer', {'id': 'd', 'name': 'a.bin', 'size': data.length});
    await Future<void>.delayed(const Duration(milliseconds: 20));
    final parts = [
      for (var o = 0; o < data.length; o += FileTransfers.chunk) data.sublist(o, min(o + FileTransfers.chunk, data.length))
    ];
    for (final (seq, part) in [(0, parts[0]), (0, parts[0]), (1, parts[1]), (2, parts[2])]) {
      ft.handle('file.chunk', {'id': 'd', 'seq': seq, 'data': base64Encode(part)});
    }
    ft.handle('file.done', {'id': 'd', 'sha256': hex((await Sha256().hash(data)).bytes)});
    for (var i = 0; i < 100 && items.single.state != FileState.done; i++) {
      await Future<void>.delayed(const Duration(milliseconds: 5));
    }
    expect(items.single.state, FileState.done, reason: items.single.error);
    expect(File(items.single.where!).readAsBytesSync(), data);
    expect(sent.where((e) => e.$1 == 'file.ack').map((e) => e.$2['seq']), [0, 0, 1, 2]);
  });

  test('sizes read nicely', () {
    expect(humanSize(900), '900 bytes');
    expect(humanSize(1536), '1.5 KB');
    expect(humanSize(25 * 1024 * 1024), '25 MB');
  });
}

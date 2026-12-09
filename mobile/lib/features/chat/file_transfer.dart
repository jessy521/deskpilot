import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:cryptography/cryptography.dart';
import 'package:path_provider/path_provider.dart';
import 'package:uuid/uuid.dart';

/// One file going to or coming from the laptop, shown as a card in the chat.
class FileItem {
  final String id;
  String name;
  final int size;
  final bool toLaptop;
  double progress = 0;
  FileState state = FileState.waiting;
  String? where; // to laptop: where it was saved there (~/Downloads/Lapwing/…); from laptop: path on this phone
  String? error;

  FileItem({required this.id, required this.name, required this.size, required this.toLaptop});

  bool get active => state == FileState.waiting || state == FileState.moving;
}

enum FileState { waiting, moving, done, failed }

String humanSize(int n) {
  if (n < 1024) return '$n bytes';
  const units = ['KB', 'MB', 'GB'];
  var s = n / 1024;
  var u = 0;
  while (s >= 1024 && u < units.length - 1) {
    s /= 1024;
    u++;
  }
  return '${s.toStringAsFixed(s < 10 ? 1 : 0)} ${units[u]}';
}

class _Up {
  final FileItem item;
  final accepted = Completer<Object>(); // true, or the reason it was refused
  final result = Completer<Map<String, dynamic>>();
  int acked = -1;
  Completer<void> ackSignal = Completer<void>();
  _Up(this.item);
}

class _Down {
  final FileItem item;
  final File tmp;
  final IOSink out;
  final HashSink sha;
  int received = 0, nextSeq = 0;
  Future<void> chain = Future.value();
  _Down(this.item, this.tmp, this.out, this.sha);
}

/// File transfer with the laptop over the encrypted control channel (see desktop transfer.py for the protocol).
/// 128 KB chunks, each acknowledged, at most [window] unacknowledged. Chunks lost on the way (a reconnect) are
/// sent again when acks stop coming; `done` goes once all are acked, and the receiver checks the SHA-256.
class FileTransfers {
  final void Function(String type, Map<String, dynamic> payload) send;
  final void Function(FileItem item) onNew;
  final void Function() changed;

  /// Where received files go (the app's documents folder; tests pass their own).
  final Future<Directory> Function() storage;

  static const chunk = 128 * 1024;
  static const window = 4;
  static const maxBytes = 200 * 1024 * 1024;
  static const _timeout = Duration(seconds: 30);
  static Duration resendAfter = const Duration(seconds: 10); // no new ack this long: send the unacked chunks again
  static const _maxStalls = 3; // ...this many times in a row, then give up

  final Map<String, _Up> _up = {};
  final Map<String, _Down> _down = {};

  FileTransfers({required this.send, required this.onNew, required this.changed, Future<Directory> Function()? storage})
      : storage = storage ?? getApplicationDocumentsDirectory;

  // ---- phone → laptop ----
  Future<void> sendFile(String path, String name) async {
    final file = File(path);
    final size = await file.length();
    final id = const Uuid().v4().replaceAll('-', '');
    final item = FileItem(id: id, name: name, size: size, toLaptop: true);
    onNew(item);
    if (size <= 0 || size > maxBytes) {
      return _fail(item, 'Files up to ${humanSize(maxBytes)} can be sent; this one is ${humanSize(size)}.');
    }
    final up = _Up(item);
    _up[id] = up;
    try {
      send('file.offer', {'id': id, 'name': name, 'size': size});
      final answer = await up.accepted.future.timeout(_timeout, onTimeout: () => 'the laptop didn\'t answer');
      if (answer != true) return _fail(item, 'Not sent: $answer');
      item.state = FileState.moving;
      changed();
      final raf = await file.open();
      final total = (size + chunk - 1) ~/ chunk;
      try {
        var next = 0, stalls = 0;
        while (up.acked < total - 1 && !up.result.isCompleted) {
          up.ackSignal = Completer<void>(); // before sending, so an ack that comes meanwhile isn't missed
          final before = up.acked;
          if (next <= up.acked) next = up.acked + 1;
          while (next < total && next - up.acked <= window) {
            await raf.setPosition(next * chunk);
            send('file.chunk', {'id': id, 'seq': next, 'data': base64Encode(await raf.read(chunk))});
            next++;
          }
          await up.ackSignal.future.timeout(resendAfter, onTimeout: () {});
          if (up.acked > before) {
            stalls = 0;
            item.progress = min(1, (up.acked + 1) * chunk / size);
            changed();
          } else if (!up.result.isCompleted) {
            if (++stalls >= _maxStalls) {
              send('file.cancel', {'id': id});
              return _fail(item, 'The laptop stopped answering (connection lost?). Try again.');
            }
            next = up.acked + 1; // send the unacked ones again
          }
        }
      } finally {
        await raf.close();
      }
      if (!up.result.isCompleted) {
        final sha = Sha256().newHashSink(); // streamed: a 200 MB video isn't loaded into memory
        await for (final part in file.openRead()) {
          sha.add(part);
        }
        sha.close();
        send('file.done', {'id': id, 'sha256': _hex((await sha.hash()).bytes)});
      }
      final r = await up.result.future.timeout(_timeout * 2, onTimeout: () => {'error': 'the laptop didn\'t confirm'});
      if (r['ok'] == true) {
        item
          ..state = FileState.done
          ..progress = 1
          ..name = r['name'] as String? ?? name
          ..where = r['path'] as String?;
        changed();
      } else {
        _fail(item, r['error'] as String? ?? 'Not saved on the laptop.');
      }
    } catch (e) {
      _fail(item, 'Not sent: $e');
    } finally {
      _up.remove(id);
    }
  }

  void _fail(FileItem item, String why) {
    item
      ..state = FileState.failed
      ..error = why;
    changed();
  }

  // ---- messages from the laptop ----
  void handle(String type, Map<String, dynamic> p) {
    final id = p['id'] as String? ?? '';
    if (id.isEmpty) return;
    final up = _up[id];
    switch (type) {
      case 'file.accept':
        if (up != null && !up.accepted.isCompleted) up.accepted.complete(true);
      case 'file.reject':
        if (up != null && !up.accepted.isCompleted) up.accepted.complete(p['error'] as String? ?? 'refused');
      case 'file.ack':
        if (up != null) {
          final s = (p['seq'] as num?)?.toInt() ?? -1;
          if (s > up.acked) up.acked = s;
          if (!up.ackSignal.isCompleted) up.ackSignal.complete();
        }
      case 'file.saved' || 'file.failed':
        if (up != null && !up.result.isCompleted) {
          up.result.complete({'ok': type == 'file.saved', ...p});
          if (!up.accepted.isCompleted) up.accepted.complete(p['error'] as String? ?? 'stopped');
          if (!up.ackSignal.isCompleted) up.ackSignal.complete();
        }
      case 'file.offer':
        _receive(id, p);
      case 'file.chunk':
        final d = _down[id];
        if (d != null) d.chain = d.chain.then((_) => _chunk(d, p));
      case 'file.done':
        final d = _down[id];
        if (d != null) d.chain = d.chain.then((_) => _done(d, p));
      case 'file.cancel':
        final d = _down.remove(id);
        if (d != null) {
          d.out.close().whenComplete(() => d.tmp.delete().catchError((_) => d.tmp));
          _fail(d.item, 'Cancelled on the laptop.');
        }
        if (up != null && !up.result.isCompleted) up.result.complete({'ok': false, 'error': 'Cancelled.'});
    }
  }

  // ---- laptop → phone: the user asked the agent for a file, so it's accepted right away ----
  Future<void> _receive(String id, Map<String, dynamic> p) async {
    final size = (p['size'] as num?)?.toInt() ?? 0;
    final name = _safeName(p['name'] as String? ?? 'file');
    final item = FileItem(id: id, name: name, size: size, toLaptop: false)..state = FileState.moving;
    onNew(item);
    if (size <= 0 || size > maxBytes) {
      send('file.reject', {'id': id, 'error': 'too big for the phone'});
      return _fail(item, 'Too big (${humanSize(size)}).');
    }
    try {
      final dir = Directory('${(await storage()).path}/Received');
      await dir.create(recursive: true);
      final tmp = File('${dir.path}/.$id.part');
      _down[id] = _Down(item, tmp, tmp.openWrite(), Sha256().newHashSink());
      send('file.accept', {'id': id});
    } catch (e) {
      send('file.reject', {'id': id, 'error': 'can\'t save on the phone'});
      _fail(item, 'Can\'t save it on this phone: $e');
    }
  }

  Future<void> _chunk(_Down d, Map<String, dynamic> p) async {
    final id = d.item.id;
    if (!_down.containsKey(id)) return;
    List<int> bytes;
    try {
      bytes = base64Decode(p['data'] as String? ?? '');
    } catch (_) {
      bytes = const [];
    }
    if ((p['seq'] as num?)?.toInt() != d.nextSeq) {
      // sent again after a lost one, or one after a gap: say what we have so far, in order
      send('file.ack', {'id': id, 'seq': d.nextSeq - 1});
      return;
    }
    if (bytes.isEmpty || d.received + bytes.length > d.item.size) return _abort(d, 'The transfer got out of step.');
    d.out.add(bytes);
    d.sha.add(bytes);
    d.received += bytes.length;
    d.nextSeq++;
    d.item.progress = d.received / d.item.size;
    send('file.ack', {'id': id, 'seq': d.nextSeq - 1});
    changed();
  }

  Future<void> _done(_Down d, Map<String, dynamic> p) async {
    final id = d.item.id;
    if (_down.remove(id) == null) return;
    await d.out.flush();
    await d.out.close();
    d.sha.close();
    final hash = _hex((await d.sha.hash()).bytes);
    if (d.received != d.item.size || hash != p['sha256']) {
      await d.tmp.delete().catchError((_) => d.tmp);
      send('file.failed', {'id': id, 'error': 'it arrived damaged'});
      return _fail(d.item, 'Arrived damaged. Ask again.');
    }
    final dest = await _unique(d.tmp.parent, d.item.name);
    await d.tmp.rename(dest.path);
    d.item
      ..state = FileState.done
      ..progress = 1
      ..name = dest.uri.pathSegments.last
      ..where = dest.path;
    send('file.saved', {'id': id, 'name': d.item.name, 'size': d.item.size});
    changed();
  }

  Future<void> _abort(_Down d, String why) async {
    _down.remove(d.item.id);
    await d.out.close().catchError((_) {});
    await d.tmp.delete().catchError((_) => d.tmp);
    send('file.failed', {'id': d.item.id, 'error': why});
    _fail(d.item, why);
  }

  static Future<File> _unique(Directory dir, String name) async {
    final dot = name.lastIndexOf('.');
    final stem = dot > 0 ? name.substring(0, dot) : name;
    final ext = dot > 0 ? name.substring(dot) : '';
    var f = File('${dir.path}/$name');
    for (var n = 1; await f.exists(); n++) {
      f = File('${dir.path}/$stem ($n)$ext');
    }
    return f;
  }

  static String _safeName(String name) {
    final base = name.split(RegExp(r'[/\\]')).last.replaceAll(RegExp(r'[\x00-\x1f\x7f:*?"<>|]'), '_').trim();
    final clean = base.replaceFirst(RegExp(r'^\.+'), '');
    return clean.isEmpty ? 'file' : (clean.length > 180 ? clean.substring(0, 180) : clean);
  }

  static String _hex(List<int> b) => b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();
}

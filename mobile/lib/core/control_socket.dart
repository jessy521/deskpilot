import 'dart:async';
import 'dart:math';

import 'package:flutter/widgets.dart';
import 'package:web_socket_channel/io.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/envelope.dart';
import 'config.dart';

/// WebSocket to the backend for one device, with auto-reconnect.
///
/// Phones drop connections silently (Android cuts off backgrounded apps, Wi-Fi ↔ mobile handover),
/// leaving a socket that looks open but delivers nothing. So we:
/// - ping every 15 s: a dead socket is noticed within ~30 s instead of minutes;
/// - when the app comes back to the foreground, check the socket with a ping and reconnect only if it
///   doesn't answer (Android reports "resumed" often; dropping a healthy socket loses in-flight messages);
/// - hold messages sent while disconnected in a small outbox and send them after reconnecting.
class ControlSocket with WidgetsBindingObserver {
  final String token;
  final String deviceId;
  final void Function(Envelope) onMessage;
  final void Function(bool connected) onConnection;

  static const _maxOutbox = 50;
  static const _maxOutboxAge = Duration(seconds: 30); // older commands are stale; drop them
  static const _maxBackoffMs = 10000; // reconnect within seconds once the network is back

  WebSocketChannel? _ch;
  StreamSubscription? _sub;
  bool _closed = false;
  bool _connecting = false;
  bool connected = false;
  int _attempt = 0;
  Timer? _retry;
  Timer? _probeTimer;
  DateTime _lastRx = DateTime(0);
  final List<(DateTime, String)> _outbox = [];

  ControlSocket({required this.token, required this.deviceId, required this.onMessage, required this.onConnection}) {
    WidgetsBinding.instance.addObserver(this);
  }

  Future<void> connect() async {
    if (_closed || _connecting) return;
    _connecting = true;
    _retry?.cancel();
    final uri = AppConfig.ws('/ws/phone', {'device_id': deviceId, 'token': token});
    try {
      final ch = IOWebSocketChannel.connect(uri, pingInterval: const Duration(seconds: 15));
      await ch.ready;
      _ch = ch;
      _attempt = 0;
      _sub = ch.stream.listen(
        (raw) {
          _lastRx = DateTime.now();
          final env = Envelope.tryParse(raw);
          if (env != null) onMessage(env);
        },
        onDone: _reconnect,
        onError: (_) => _reconnect(),
        cancelOnError: true,
      );
      connected = true;
      onConnection(true);
      _flush();
    } catch (_) {
      _connecting = false;
      _reconnect();
      return;
    }
    _connecting = false;
  }

  void send(Envelope env) {
    if (_closed) return;
    final data = env.encode();
    if (!connected || _ch == null) {
      _outbox.add((DateTime.now(), data));
      if (_outbox.length > _maxOutbox) _outbox.removeAt(0);
      return;
    }
    try {
      _ch!.sink.add(data);
    } catch (_) {
      _outbox.add((DateTime.now(), data));
      _reconnect();
    }
  }

  void _flush() {
    final now = DateTime.now();
    final pending = _outbox.where((e) => now.difference(e.$1) < _maxOutboxAge).map((e) => e.$2).toList();
    _outbox.clear();
    for (final d in pending) {
      _ch?.sink.add(d);
    }
  }

  void _reconnect() {
    if (connected) {
      connected = false;
      onConnection(false);
    }
    _sub?.cancel();
    _sub = null;
    try {
      _ch?.sink.close();
    } catch (_) {}
    _ch = null;
    if (_closed || _connecting) return;
    final delay = Duration(milliseconds: min(_maxBackoffMs, 1000 * pow(2, _attempt++).toInt()));
    _retry?.cancel();
    _retry = Timer(delay, connect);
  }

  /// Back in the foreground: the socket may have died while we were away. Ask the server for a pong
  /// (it answers `ping` itself); reconnect only if nothing comes back within 5 s.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed || _closed) return;
    if (!connected) {
      _attempt = 0;
      _retry?.cancel();
      connect();
      return;
    }
    final sent = DateTime.now();
    send(Envelope(type: 'ping', payload: const {}));
    _probeTimer?.cancel();
    _probeTimer = Timer(const Duration(seconds: 5), () {
      if (_lastRx.isBefore(sent) && !_closed) {
        _attempt = 0;
        _reconnect();
      }
    });
  }

  void close() {
    _closed = true;
    WidgetsBinding.instance.removeObserver(this);
    _retry?.cancel();
    _probeTimer?.cancel();
    _sub?.cancel();
    _ch?.sink.close();
  }
}

import 'dart:async';
import 'dart:math';

import 'package:web_socket_channel/web_socket_channel.dart';

import '../models/envelope.dart';
import 'config.dart';

/// WebSocket to the backend for one device, with auto-reconnect.
class ControlSocket {
  final String token;
  final String deviceId;
  final void Function(Envelope) onMessage;
  final void Function(bool connected) onConnection;

  WebSocketChannel? _ch;
  StreamSubscription? _sub;
  bool _closed = false;
  int _attempt = 0;

  ControlSocket({required this.token, required this.deviceId, required this.onMessage, required this.onConnection});

  Future<void> connect() async {
    if (_closed) return;
    final uri = AppConfig.ws('/ws/phone', {'device_id': deviceId, 'token': token});
    try {
      _ch = WebSocketChannel.connect(uri);
      await _ch!.ready;
      _attempt = 0;
      onConnection(true);
      _sub = _ch!.stream.listen(
        (raw) {
          final env = Envelope.tryParse(raw);
          if (env != null) onMessage(env);
        },
        onDone: _reconnect,
        onError: (_) => _reconnect(),
        cancelOnError: true,
      );
    } catch (_) {
      _reconnect();
    }
  }

  void send(Envelope env) {
    if (_closed) return;
    try {
      _ch?.sink.add(env.encode());
    } catch (_) {/* socket closing; reconnect will handle it */}
  }

  void _reconnect() {
    onConnection(false);
    _sub?.cancel();
    if (_closed) return;
    final delay = Duration(milliseconds: min(30000, 1000 * pow(2, _attempt++).toInt()));
    Future.delayed(delay, connect);
  }

  void close() {
    _closed = true;
    _sub?.cancel();
    _ch?.sink.close();
  }
}

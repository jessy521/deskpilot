import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

import '../../core/control_socket.dart';
import '../../models/envelope.dart';
import '../../models/models.dart';

/// State for one laptop session: chat, tool events, approvals, agent status.
class SessionController extends ChangeNotifier {
  final String deviceId;
  final String token;
  late final ControlSocket _socket;
  final String sessionId = const Uuid().v4();

  final List<Object> timeline = []; // ChatMessage | ToolEvent
  final Map<String, ToolEvent> _tools = {};
  ChatMessage? _streaming;

  bool connected = false;
  bool deviceOnline = true;
  String agentState = 'idle';
  String? agentDetail;
  ApprovalRequest? pendingApproval;

  /// Set by the session screen: opens the live screen in take-over mode.
  VoidCallback? onTakeControl;

  SessionController({required this.deviceId, required this.token}) {
    _socket = ControlSocket(
      token: token,
      deviceId: deviceId,
      onMessage: _onMessage,
      onConnection: (c) {
        connected = c;
        notifyListeners();
      },
    );
    _socket.connect();
  }

  bool get busy => agentState != 'idle';

  // ---- outgoing ----
  void sendText(String text) {
    if (text.trim().isEmpty) return;
    timeline.add(ChatMessage(Sender.user, text.trim()));
    _send('chat.user', {'text': text.trim()});
    notifyListeners();
  }

  void cancel() => _send('agent.cancel', {});
  void startStream() => _send('stream.start', {});
  void stopStream() => _send('stream.stop', {});

  void respondApproval(bool approved, {bool remember = false}) {
    final req = pendingApproval;
    if (req == null) return;
    _send('approval.response', {'call_id': req.callId, 'approved': approved, 'remember': remember});
    pendingApproval = null;
    notifyListeners();
  }

  bool _disposed = false;

  void _send(String type, Map<String, dynamic> payload) {
    if (_disposed) return;
    _socket.send(Envelope(type: type, payload: payload, sessionId: sessionId));
  }

  // ---- incoming ----
  void _onMessage(Envelope env) {
    final p = env.payload;
    switch (env.type) {
      case 'device.status':
        deviceOnline = p['online'] == true;
      case 'chat.agent.delta':
        if (_streaming == null) {
          _streaming = ChatMessage(Sender.agent, '');
          timeline.add(_streaming!);
        }
        _streaming!.text += p['text'] as String? ?? '';
      case 'chat.agent.done':
        final text = p['text'] as String? ?? '';
        var msg = _streaming;
        if (msg == null && (text.isNotEmpty || p['options'] != null || p['handover'] != null)) {
          msg = ChatMessage(Sender.agent, text);
          timeline.add(msg);
        }
        if (msg != null) {
          msg.options = ((p['options'] as List?) ?? const []).map((e) => '$e').toList();
          msg.handover = p['handover'] as String?;
        }
        _streaming = null;
      case 'agent.status':
        agentState = p['state'] as String? ?? 'idle';
        agentDetail = p['detail'] as String?;
        if (agentState != 'thinking') _streaming = null; // new text after a tool = new bubble
      case 'tool.call':
        final t = ToolEvent(
          callId: p['call_id'] as String,
          name: p['name'] as String,
          args: (p['args'] as Map?)?.cast<String, dynamic>() ?? {},
          risk: p['risk'] as String? ?? 'low',
        );
        _tools[t.callId] = t;
        timeline.add(t);
      case 'tool.result':
        final t = _tools[p['call_id']];
        if (t != null) {
          t.ok = p['ok'] as bool?;
          t.summary = p['summary'] as String? ?? '';
        }
      case 'approval.request':
        pendingApproval = ApprovalRequest.fromPayload(p);
      case 'error':
        timeline.add(ChatMessage(Sender.system, p['message'] as String? ?? 'Error'));
    }
    notifyListeners();
  }

  @override
  void dispose() {
    _send('stream.stop', {});
    _disposed = true;
    _socket.close();
    super.dispose();
  }
}

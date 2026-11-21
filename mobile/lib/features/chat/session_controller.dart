import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:uuid/uuid.dart';

import '../../core/control_socket.dart';
import '../../core/e2ee.dart';
import '../../models/envelope.dart';
import '../../models/models.dart';

/// End-to-end encryption state with this laptop.
enum Secure { loading, off, ready, required, settingUp, denied }

/// State for one laptop session: chat, tool events, approvals, agent status.
/// Once encryption is set up, every message to/from the laptop is sealed (see core/e2ee.dart);
/// the backend only relays ciphertext.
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

  // ---- end-to-end encryption ----
  Secure secure = Secure.loading;
  DeviceKeys? keys;
  String? setupCode; // 6 digits to compare with the Mac's dialog
  String? setupError;
  Handshake? _hs;
  String? _hid;
  late final Future<void> _ready;
  Future<void> _sendChain = Future.value();
  Future<void> _recvChain = Future.value();

  SessionController({required this.deviceId, required this.token}) {
    _ready = _loadKeys();
    _socket = ControlSocket(
      token: token,
      deviceId: deviceId,
      onMessage: _onMessage,
      onConnection: (c) {
        connected = c;
        if (c) refreshLaptopState(); // know whether it's locked before showing Wake/Lock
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

  /// Direct laptop commands (no AI round trip). The laptop replies with `system.status`.
  // ---- voice: the laptop turns a recorded clip into text with its AI providers ----
  final Map<String, Completer<String>> _voice = {};

  /// Sends a recorded clip (encrypted like everything else) and returns the transcript.
  Future<String> transcribeVoice(List<int> audio, {String mime = 'audio/mp4', String context = ''}) {
    if (!connected || !deviceOnline) return Future.error(Exception('your laptop isn\'t connected'));
    final id = const Uuid().v4();
    final c = Completer<String>();
    _voice[id] = c;
    _send('voice.transcribe', {'id': id, 'audio': base64.encode(audio), 'mime': mime, 'context': context});
    return c.future.timeout(const Duration(seconds: 60), onTimeout: () {
      _voice.remove(id);
      throw TimeoutException('the laptop didn\'t answer');
    });
  }

  void lockLaptop() => _send('system.lock', {});
  void wakeLaptop() => _send('system.wake', {});
  void refreshLaptopState() => _send('system.status', {});
  bool? laptopLocked;
  bool? displayAsleep;

  /// Wake only makes sense when the Mac is locked or its display is off.
  final ValueNotifier<bool> wakeNeeded = ValueNotifier(false);

  /// Short-lived confirmation for the UI (shown as a snackbar, not added to the chat).
  String? notice;
  int noticeSeq = 0;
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

  /// Sends in order; sealed once this phone has the laptop's key (unless [clear], for key setup).
  void _send(String type, Map<String, dynamic> payload, {bool clear = false}) {
    if (_disposed) return;
    _sendChain = _sendChain.then((_) async {
      await _ready;
      final k = keys;
      if (k == null || clear) {
        _socket.send(Envelope(type: type, payload: payload, sessionId: sessionId));
        return;
      }
      final box = await k.sealJson({'type': type, 'payload': payload, 'session_id': sessionId}, 'p2d');
      _socket.send(Envelope(type: 'e2ee.msg', payload: {'c': box}, sessionId: sessionId));
    }).catchError((Object e) => debugPrint('send failed: $e'));
  }

  // ---- encryption setup ----
  Future<void> _loadKeys() async {
    final k = await E2eeStore.load(deviceId);
    if (k != null) keys = await DeviceKeys.derive(k, deviceId);
    secure = keys == null ? Secure.off : Secure.ready;
    if (!_disposed) notifyListeners();
  }

  /// Starts key setup; the user then confirms the same 6-digit code in a dialog on the Mac.
  Future<void> startSecureSetup() async {
    _hs = await Handshake.start(deviceId);
    _hid = const Uuid().v4();
    secure = Secure.settingUp;
    setupCode = null;
    setupError = null;
    notifyListeners();
    _send('e2ee.hello', {'pub': base64.encode(_hs!.phonePub), 'hid': _hid}, clear: true);
  }

  void cancelSecureSetup() {
    _hs = null;
    setupCode = null;
    secure = keys == null ? Secure.off : Secure.ready;
    notifyListeners();
  }

  Future<void> _onSetupMessage(Envelope env) async {
    final p = env.payload;
    if (_hs == null || p['hid'] != _hid) return; // not our attempt
    switch (env.type) {
      case 'e2ee.offer':
        setupCode = await _hs!.onOffer(base64.decode(p['pub'] as String));
      case 'e2ee.key':
        final k = await _hs!.openDeviceKey(base64.decode(p['box'] as String));
        await E2eeStore.save(deviceId, k);
        keys = await DeviceKeys.derive(k, deviceId);
        secure = Secure.ready;
        _hs = null;
        setupCode = null;
        timeline.add(ChatMessage(Sender.info, '🔒 End-to-end encryption is on for this laptop.'));
      case 'e2ee.denied':
        _hs = null;
        setupCode = null;
        setupError = p['reason'] as String? ?? 'declined';
        secure = Secure.denied;
    }
  }

  // ---- incoming ----
  void _onMessage(Envelope env) {
    _recvChain = _recvChain.then((_) => _handle(env)).catchError((Object e) => debugPrint('recv failed: $e'));
  }

  Future<void> _handle(Envelope env) async {
    await _ready;
    if (env.type.startsWith('e2ee.') && env.type != 'e2ee.msg') {
      await _onSetupMessage(env);
      notifyListeners();
      return;
    }
    var e = env;
    if (env.type == 'e2ee.msg') {
      final k = keys;
      if (k == null) {
        secure = Secure.required; // laptop encrypts, but this phone has no key yet
        notifyListeners();
        return;
      }
      try {
        final inner = await k.openJson(env.payload['c'] as String, 'd2p');
        e = Envelope(
          type: inner['type'] as String,
          payload: ((inner['payload'] as Map?) ?? const {}).cast<String, dynamic>(),
          sessionId: inner['session_id'] as String?,
        );
      } catch (_) {
        return; // tampered, replayed or not for us
      }
    } else if (env.type == 'error') {
      final code = env.payload['code'];
      if (code == 'e2ee_required') {
        secure = Secure.required;
      } else if (code == 'e2ee_not_set_up' && keys != null) {
        // the laptop reset its key: ours is useless now
        await E2eeStore.forget(deviceId);
        keys = null;
        secure = Secure.off;
      }
      if (keys != null || code == 'e2ee_required' || code == 'e2ee_not_set_up') {
        notifyListeners(); // with a key, unencrypted errors could be forged by the relay: don't show them
        return;
      }
    } else if (keys != null && env.type != 'device.status' && env.type != 'pong') {
      return; // with encryption on, ignore anything the relay sends unencrypted
    }
    _apply(e);
  }

  void _apply(Envelope env) {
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
      case 'voice.text':
        final c = _voice.remove(p['id']);
        if (c != null) {
          final err = p['error'] as String?;
          err != null ? c.completeError(Exception(err)) : c.complete(p['text'] as String? ?? '');
        }
        return; // nothing to redraw
      case 'system.status':
        laptopLocked = p['locked'] as bool?;
        displayAsleep = p['display_asleep'] as bool?;
        wakeNeeded.value = laptopLocked == true || displayAsleep == true;
        final what = switch (p['action']) {
          'lock' => laptopLocked == true ? '🔒 Laptop locked' : 'Couldn\'t lock the laptop',
          'wake' => laptopLocked == true ? 'Screen is on — it\'s locked. Unlock in Take control.' : 'Screen is on',
          _ => null, // a status check: just update the menu, no message
        };
        if (what != null) {
          notice = what;
          noticeSeq++;
        }
      case 'error':
        timeline.add(ChatMessage(Sender.system, p['message'] as String? ?? 'Error'));
    }
    notifyListeners();
  }

  @override
  void dispose() {
    wakeNeeded.dispose();
    _send('stream.stop', {});
    _disposed = true;
    _sendChain.whenComplete(_socket.close); // let the (sealed) stop go out first
    super.dispose();
  }
}

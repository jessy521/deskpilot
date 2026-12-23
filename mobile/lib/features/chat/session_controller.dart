import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart' show Clipboard, ClipboardData;
import 'package:flutter/widgets.dart' show WidgetsBinding;
import 'package:uuid/uuid.dart';

import '../../core/control_socket.dart';
import '../../core/e2ee.dart';
import '../../models/envelope.dart';
import '../../models/models.dart';
import '../../models/models_state.dart';
import '../../models/policy_state.dart';
import 'file_transfer.dart';

/// Whether this phone can talk to the laptop: it needs the pair key from scanning the laptop's QR.
enum Secure { loading, ready, notPaired }

/// State for one laptop session: chat, tool events, approvals, agent status.
/// Every message to/from the laptop is end-to-end encrypted with this phone's own pair key
/// (see core/e2ee.dart); the backend only relays ciphertext. There is no unencrypted mode.
class SessionController extends ChangeNotifier {
  final String deviceId;
  final String token;
  late final ControlSocket _socket;
  final String sessionId = const Uuid().v4();

  final List<Object> timeline = []; // ChatMessage | ToolEvent | FileItem
  final Map<String, ToolEvent> _tools = {};
  ChatMessage? _streaming;

  /// Newest numbered message from the laptop (`seq` in final answers, tool steps, errors). After a reconnect
  /// the phone asks for everything after it (`session.sync`), and skips numbered messages it already has.
  int? _lastSeq;

  bool connected = false;
  bool deviceOnline = true;

  /// Whether the laptop said it went to sleep, and whether a wake request is waiting (see sleep_state.dart).
  SleepState sleep = SleepState.none;

  /// Set when a wake request couldn't even be queued: the laptop is off or has no internet.
  String? wakeError;
  Timer? _wakeTimer;
  String agentState = 'idle';
  String? agentDetail;
  ApprovalRequest? pendingApproval;

  /// True while the full-screen view is open: it shows approvals as a floating tile, so the chat screen
  /// doesn't open its sheet on top of it (in landscape the sheet's buttons ended up off screen).
  bool fullScreenOpen = false;

  void setFullScreen(bool open) {
    fullScreenOpen = open;
    // called from a route's initState/dispose: notify after this frame, not while the tree is locked
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!_disposed) notifyListeners();
    });
  }

  /// Set by the session screen: opens the live screen in take-over mode.
  VoidCallback? onTakeControl;

  // ---- end-to-end encryption ----
  Secure secure = Secure.loading;
  PairKeys? keys;
  String phoneId = '';

  /// Video key for the current streaming session (the laptop makes a new one each time it streams).
  final ValueNotifier<String?> mediaKey = ValueNotifier(null);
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
        if (c) {
          _catchUp(); // replies, tool steps and approvals sent while this phone was offline
          refreshLaptopState(); // know whether it's locked before showing Wake/Lock
        }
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

  // ---- files, both ways (see file_transfer.dart) ----
  late final FileTransfers files = FileTransfers(
    send: _send,
    onNew: (item) {
      timeline.add(item);
      notifyListeners();
    },
    changed: () {
      if (!_disposed) notifyListeners();
    },
  );

  /// Send a file from this phone; it's saved in ~/Downloads/Lapwing on the laptop.
  Future<void> sendFile(String path, String name) => files.sendFile(path, name);

  /// Ask the laptop for what this phone missed: numbered messages after [_lastSeq] (none on a fresh start),
  /// then its current status and any approval still waiting. It ends with `session.synced`.
  void _catchUp() => _send('session.sync', {'after': _lastSeq});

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

  /// Wake a sleeping laptop. This goes to the backend itself, not the laptop (it's asleep), and carries no
  /// content; the backend hands it over the next time the laptop checks in.
  void wakeFromSleep() {
    wakeError = null;
    sleep = sleep.requested(DateTime.now());
    _socket.send(Envelope(type: 'wake', payload: const {}));
    _watchWake();
    notifyListeners();
  }

  /// Redraw when a pending wake request runs out, so the screen can say the laptop didn't wake.
  void _watchWake() {
    _wakeTimer?.cancel();
    final at = sleep.wakeAt;
    if (at == null) return;
    final left = at.add(SleepState.wakeExpiry).difference(DateTime.now());
    if (left.isNegative) return;
    _wakeTimer = Timer(left + const Duration(seconds: 1), () {
      if (!_disposed) notifyListeners();
    });
  }

  void lockLaptop() => _send('system.lock', {});
  void wakeLaptop() => _send('system.wake', {});
  void refreshLaptopState() {
    _send('system.status', {});
    _probe();
  }

  /// Whether the laptop actually answers. The backend can only say its socket is open; a Mac that just
  /// went to sleep keeps looking online for a few seconds. null = not known yet.
  bool? responding;
  Timer? _probeTimer;

  /// Expect an answer within a few seconds of asking; if none comes, the laptop is asleep or stuck.
  void _probe() {
    if (_probeTimer?.isActive == true) return;
    _probeTimer = Timer(const Duration(seconds: 6), () {
      if (_disposed) return;
      responding = false;
      notifyListeners();
    });
  }

  void _heard() {
    _probeTimer?.cancel();
    if (responding != true) {
      responding = true;
      notifyListeners();
    }
  }

  bool? laptopLocked;
  bool? displayAsleep;

  /// Wake only makes sense when the Mac is locked or its display is off.
  final ValueNotifier<bool> wakeNeeded = ValueNotifier(false);

  /// Short-lived confirmation for the UI (shown as a snackbar, not added to the chat).
  String? notice;
  int noticeSeq = 0;

  /// This phone's permission rules on the laptop: set and enforced there; the app only shows them.
  PolicyState policy = PolicyState.unknown;

  /// Privacy curtain (desktop curtain.py): the laptop's own monitor black and its keyboard/mouse blocked.
  bool curtainOn = false;

  /// Whether the laptop can draw one at all (false when the agent runs without the menu bar app).
  bool curtainAvailable = true;

  /// Only a phone with full access may use it; the laptop checks that too.
  bool get curtainAllowed => policy.fullAccess && !policy.paused;

  void setCurtain(bool on) => _send('curtain.set', {'on': on});

  /// The AI model the laptop uses (desktop agent/models.py): the main one and what it can switch to.
  /// Keys are only ever added on the laptop; the phone picks among models that have one there.
  ModelsState models = ModelsState.unknown;

  void setModel(String model) => _send('models.set', {'model': model});

  void _notice(String msg) {
    notice = msg;
    noticeSeq++;
    notifyListeners();
  }

  // ---- clipboard (text): see desktop clipboard.py ----
  /// Send this phone's clipboard text to the laptop's clipboard; with [paste], the laptop also presses ⌘V/Ctrl+V.
  /// Reads the clipboard only now, when the user asked (iOS shows a notice each time an app reads it).
  Future<void> sendClipboard({bool paste = false}) async {
    final text = (await Clipboard.getData(Clipboard.kTextPlain))?.text ?? '';
    if (text.isEmpty) {
      _notice('Your phone\'s clipboard has no text to send.');
      return;
    }
    _send('clipboard.set', {'text': text, 'paste': paste});
  }

  /// Ask for the laptop's clipboard text; it arrives as `clipboard.text` and goes on this phone's clipboard.
  void fetchClipboard() => _send('clipboard.get', {});

  static String _preview(String s) {
    final one = s.replaceAll(RegExp(r'\s+'), ' ').trim();
    return one.length <= 40 ? one : '${one.substring(0, 40)}…';
  }

  bool _streamWanted = false;
  void startStream() {
    _streamWanted = true;
    _send('stream.start', {});
    _probe();
  }

  void stopStream() {
    _streamWanted = false;
    _send('stream.stop', {});
  }

  void respondApproval(bool approved, {bool remember = false}) {
    final req = pendingApproval;
    if (req == null) return;
    _send('approval.response', {'call_id': req.callId, 'approved': approved, 'remember': remember});
    pendingApproval = null;
    notifyListeners();
  }

  bool _disposed = false;

  /// Sends in order, always sealed with this phone's pair key. Without a key nothing is sent.
  void _send(String type, Map<String, dynamic> payload) {
    if (_disposed) return;
    _sendChain = _sendChain.then((_) async {
      await _ready;
      final k = keys;
      if (k == null) return;
      final box = await k.sealJson({'type': type, 'payload': payload, 'session_id': sessionId}, 'p2d');
      _socket.send(Envelope(type: 'e2ee.msg', payload: {'from': phoneId, 'c': box}, sessionId: sessionId));
    }).catchError((Object e) => debugPrint('send failed: $e'));
  }

  /// After pairing again from this screen: use the new key and pick up where the user left off.
  Future<void> reloadKeys() async {
    await _loadKeys();
    if (secure == Secure.ready) {
      refreshLaptopState();
      if (_streamWanted) _send('stream.start', {});
    }
  }

  // ---- keys ----
  Future<void> _loadKeys() async {
    final me = await PhoneIdentity.load();
    phoneId = me.id;
    final k = await LaptopKeyStore.load(deviceId);
    if (k != null) keys = await PairKeys.derive(k, deviceId, phoneId);
    secure = keys == null ? Secure.notPaired : Secure.ready;
    if (!_disposed) notifyListeners();
  }

  // ---- incoming ----
  void _onMessage(Envelope env) {
    _recvChain = _recvChain.then((_) => _handle(env)).catchError((Object e) => debugPrint('recv failed: $e'));
  }

  Future<void> _handle(Envelope env) async {
    await _ready;
    final p = env.payload;
    switch (env.type) {
      case 'device.status': // from the backend itself: online, asleep, wake requested (no content)
        _apply(env);
        return;
      case 'error': // from the backend itself
        if (p['code'] == 'device_offline' && sleep.wakeAt != null) {
          sleep = SleepState.none;
          wakeError = 'Your laptop is off or has no internet, so it can\'t be woken. Lapwing can only wake '
              'a laptop that went to sleep.';
          notifyListeners();
        }
        return;
      case 'e2ee.reject': // the laptop doesn't know this phone's key (e.g. removed on the laptop)
        if (p['to'] == phoneId) {
          secure = Secure.notPaired;
          _heard(); // the laptop is awake and answering; it just doesn't know this phone
          // it was disconnected on the laptop: drop the stale key so the laptop list shows "Not paired"
          await LaptopKeyStore.forget(deviceId);
          notifyListeners();
        }
        return;
      case 'e2ee.msg':
        final k = keys;
        if (k == null || p['to'] != phoneId) return; // a copy sealed for another phone
        try {
          final inner = await k.openJson(p['c'] as String, 'd2p');
          _heard();
          _apply(Envelope(
            type: inner['type'] as String,
            payload: ((inner['payload'] as Map?) ?? const {}).cast<String, dynamic>(),
            sessionId: inner['session_id'] as String?,
          ));
        } catch (_) {/* tampered, replayed or not for us */}
        return;
      default:
        return; // nothing unencrypted is trusted
    }
  }

  void _apply(Envelope env) {
    final p = env.payload;
    // first: a file chunk's `seq` is its chunk number, not the laptop's message number below
    if (env.type.startsWith('file.')) {
      files.handle(env.type, p);
      return;
    }
    final seq = p['seq'];
    if (seq is int) {
      final last = _lastSeq;
      if (last != null && seq <= last) return; // already have it (sent again while catching up)
      _lastSeq = seq;
    }
    switch (env.type) {
      case 'session.synced':
        final s = p['seq'];
        if (s is int && (_lastSeq == null || s > _lastSeq!)) _lastSeq = s;
        return;
      case 'device.status':
        final wasOnline = deviceOnline;
        deviceOnline = p['online'] == true;
        sleep = SleepState.fromJson(p);
        if (sleep.asleep || deviceOnline) wakeError = null;
        _watchWake();
        if (!deviceOnline) {
          responding = false;
          _probeTimer?.cancel();
        } else if (!wasOnline || responding == false) {
          // the laptop is back (e.g. woke up): pick up where the user left off
          responding = null;
          _catchUp(); // the laptop's own connection dropped: it may have finished things meanwhile
          refreshLaptopState();
          if (_streamWanted) _send('stream.start', {});
        }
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
          // The final message has the whole answer: it repairs text if streamed pieces were lost in a drop
          // (and adds notes like "Paused after N steps"). A shorter one ("Stopped.") keeps what streamed.
          if (text.length >= msg.text.length) msg.text = text;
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
      case 'stream.key':
        mediaKey.value = p['key'] as String?;
        return;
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
      case 'clipboard.text':
        final text = p['text'] as String? ?? '';
        if (text.isEmpty) return;
        Clipboard.setData(ClipboardData(text: text));
        final cut = p['cut'] == true ? ' (shortened)' : '';
        _notice('📋 Laptop clipboard is on your phone: “${_preview(text)}”$cut');
        return;
      case 'clipboard.status':
        final err = p['error'] as String?;
        if (p['ok'] != true) {
          _notice(err ?? 'Couldn\'t use the laptop\'s clipboard.');
        } else if (err != null) {
          _notice(err); // copied, but the paste keypress didn't go through
        } else {
          _notice(p['action'] == 'paste' ? '📋 Pasted on the laptop' : '📋 Sent to the laptop\'s clipboard');
        }
        return;
      case 'policy.state':
        policy = PolicyState.fromJson(p);
      case 'models.state':
        models = ModelsState.fromJson(p);
        final msg = p['message'] as String?;
        if (msg != null && msg.isNotEmpty) {
          _notice(msg);
          return;
        }
      case 'curtain.state':
        final was = curtainOn;
        curtainOn = p['on'] == true;
        curtainAvailable = p['available'] != false;
        final msg = p['message'] as String?;
        if (msg != null) {
          _notice(msg);
          return;
        }
        if (curtainOn != was) {
          _notice(curtainOn ? '🕶 Curtain on: the laptop\'s screen is black and its keyboard is blocked'
              : 'Curtain off: the laptop\'s screen shows again');
          return;
        }
      case 'error':
        timeline.add(ChatMessage(Sender.system, p['message'] as String? ?? 'Error'));
    }
    notifyListeners();
  }

  @override
  void dispose() {
    wakeNeeded.dispose();
    _probeTimer?.cancel();
    _wakeTimer?.cancel();
    mediaKey.dispose();
    _send('stream.stop', {});
    _disposed = true;
    _sendChain.whenComplete(_socket.close); // let the (sealed) stop go out first
    super.dispose();
  }
}

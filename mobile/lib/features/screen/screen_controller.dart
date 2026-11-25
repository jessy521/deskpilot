import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:livekit_client/livekit_client.dart';

import '../../core/e2ee.dart';

/// One LiveKit connection to the laptop's room: the screen track, plus take-over input.
///
/// Input goes over the LiveKit data channel (topic `input`) rather than the backend
/// WebSocket, so taps reach the laptop with video-like latency.
///
/// End-to-end encrypted: video frames use the session's [mediaKey] (sent by the laptop over this
/// phone's encrypted channel); input and control replies are sealed with this phone's pair [keys].
class ScreenController extends ChangeNotifier {
  final Future<Map<String, dynamic>> Function() fetchToken;
  final String mediaKey;
  final PairKeys keys;

  Room? _room;
  Future<void> _sendChain = Future.value();
  EventsListener<RoomEvent>? _listener;
  VideoTrack? track;
  String? error;
  bool _disposed = false;
  Timer? _trustPoll;

  // Take-over state, as reported by the laptop
  bool controlOn = false;
  bool controlAllowed = true;
  bool trusted = true; // macOS Accessibility permission granted to Lapwing
  double screenW = 16, screenH = 10;
  // Windows lock screen: [locked] while the PC shows it; [unlockOn] when its unlock service is installed.
  // With this PC's [unlock] key, input is sealed for that service, so you can type your PIN.
  bool locked = false, unlockOn = false;
  UnlockKeys? unlock;

  ScreenController({required this.fetchToken, required this.mediaKey, required this.keys}) {
    loadUnlockKey();
    _connect();
  }

  /// (Re)load this PC's unlock key, e.g. right after scanning its unlock code.
  Future<void> loadUnlockKey() async {
    final k = await UnlockKeyStore.load(keys.deviceId);
    _set(() => unlock = k);
  }

  /// Locked, the unlock service is on, and this phone has its key: taps and typing reach the lock screen.
  bool get canUnlock => locked && unlockOn && unlock != null;

  double get aspect => screenW / screenH;

  Future<void> _connect() async {
    try {
      final t = await fetchToken();
      // the laptop's key for this streaming session: LiveKit's servers relay video they cannot decode
      final kp = await BaseKeyProvider.create();
      await kp.setSharedKey(mediaKey);
      final room = Room(
          roomOptions: RoomOptions(adaptiveStream: false, dynacast: true, encryption: E2EEOptions(keyProvider: kp)));
      _listener = room.createListener()
        ..on<TrackSubscribedEvent>((e) {
          if (e.track is VideoTrack) _set(() => track = e.track as VideoTrack);
        })
        ..on<TrackUnsubscribedEvent>((_) => _set(() => track = null))
        ..on<RoomDisconnectedEvent>((_) => _set(() {
              track = null;
              controlOn = false;
            }))
        ..on<DataReceivedEvent>(_onData);
      await room.connect(t['url'] as String, t['token'] as String);
      if (_disposed) {
        await room.disconnect();
        return;
      }
      _room = room;
      // pick up a track that was already being published
      for (final p in room.remoteParticipants.values) {
        for (final pub in p.videoTrackPublications) {
          if (pub.track != null) _set(() => track = pub.track as VideoTrack);
        }
      }
      send({'t': 'hello'}); // ask the laptop for screen size / control state
    } catch (e) {
      _set(() => error = 'Screen unavailable: $e');
    }
  }

  void _onData(DataReceivedEvent e) async {
    if (e.topic != 'input_state') return;
    try {
      final outer = jsonDecode(utf8.decode(e.data)) as Map<String, dynamic>;
      if (outer['to'] != keys.phoneId) return; // a copy for another phone
      final m = await keys.openJson(outer['c'] as String, 'd2p', input: true);
      _set(() {
        controlOn = m['on'] == true;
        controlAllowed = m['allowed'] != false;
        trusted = m['trusted'] != false;
        locked = m['locked'] == true;
        unlockOn = m['unlock'] == true;
        final w = (m['w'] as num?)?.toDouble();
        final h = (m['h'] as num?)?.toDouble();
        if (w != null && h != null && w > 0 && h > 0) {
          screenW = w;
          screenH = h;
        }
      });
      _pollTrustIfNeeded();
    } catch (_) {}
  }

  static const _inputTypes = {'move', 'click', 'down', 'up', 'scroll', 'text', 'key'};

  /// Send one input event. Pointer moves are lossy (newest wins); everything else is reliable.
  void send(Map<String, dynamic> event, {bool reliable = true}) {
    final lp = _room?.localParticipant;
    if (lp == null) return;
    // sealed in order (sealing is async), so a click can't overtake the move before it
    _sendChain = _sendChain.then((_) async {
      var e = event;
      final u = unlock;
      if (canUnlock && u != null && _inputTypes.contains(event['t'])) {
        // for the PC's unlock service only: the Lapwing agent relays it without being able to read it
        e = {'t': 'unlock', 'c': await u.sealEvent(event)};
      }
      final box = await keys.sealJson(e, 'p2d', input: true);
      await lp.publishData(utf8.encode(jsonEncode({'f': keys.phoneId, 'c': box})), reliable: reliable, topic: 'input');
    }).catchError((_) {});
  }

  void setControl(bool on) => send({'t': 'ctl', 'on': on});

  /// While controlling without Accessibility permission, re-ask the laptop every few seconds
  /// so the warning disappears as soon as the user grants it on the Mac.
  void _pollTrustIfNeeded() {
    if (controlOn && !trusted) {
      _trustPoll ??= Timer.periodic(const Duration(seconds: 3), (_) => send({'t': 'hello'}));
    } else {
      _trustPoll?.cancel();
      _trustPoll = null;
    }
  }

  void _set(VoidCallback f) {
    if (_disposed) return;
    f();
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _trustPoll?.cancel();
    if (controlOn) setControl(false);
    _listener?.dispose();
    _room?.disconnect();
    super.dispose();
  }
}

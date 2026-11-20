import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:livekit_client/livekit_client.dart';

import '../../core/e2ee.dart';

/// One LiveKit connection to the laptop's room: the screen track, plus take-over input.
///
/// Input goes over the LiveKit data channel (topic `input`) rather than the backend
/// WebSocket, so taps reach the laptop with video-like latency.
class ScreenController extends ChangeNotifier {
  final Future<Map<String, dynamic>> Function() fetchToken;
  final VoidCallback onStart; // tells the desktop to start publishing
  final VoidCallback onStop;
  final DeviceKeys? keys; // set once end-to-end encryption is on: video frames + input are encrypted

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
  bool trusted = true; // macOS Accessibility permission granted to DeskPilot
  double screenW = 16, screenH = 10;

  ScreenController({required this.fetchToken, required this.onStart, required this.onStop, this.keys}) {
    _connect();
  }

  double get aspect => screenW / screenH;

  Future<void> _connect() async {
    try {
      final t = await fetchToken();
      E2EEOptions? encryption;
      if (keys != null) {
        // same shared key as the laptop: LiveKit's servers relay video they cannot decode
        final kp = await BaseKeyProvider.create();
        await kp.setSharedKey(keys!.mediaKey);
        encryption = E2EEOptions(keyProvider: kp);
      }
      final room = Room(roomOptions: RoomOptions(adaptiveStream: false, dynacast: true, encryption: encryption));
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
      onStart();
      send({'t': 'hello'}); // ask the laptop for screen size / control state
    } catch (e) {
      _set(() => error = 'Screen unavailable: $e');
    }
  }

  void _onData(DataReceivedEvent e) async {
    if (e.topic != 'input_state') return;
    try {
      final k = keys;
      final m = k == null
          ? jsonDecode(utf8.decode(e.data)) as Map<String, dynamic>
          : await k.openJson(utf8.decode(e.data), 'd2p', input: true);
      _set(() {
        controlOn = m['on'] == true;
        controlAllowed = m['allowed'] != false;
        trusted = m['trusted'] != false;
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

  /// Send one input event. Pointer moves are lossy (newest wins); everything else is reliable.
  void send(Map<String, dynamic> event, {bool reliable = true}) {
    final lp = _room?.localParticipant;
    if (lp == null) return;
    final k = keys;
    if (k == null) {
      lp.publishData(utf8.encode(jsonEncode(event)), reliable: reliable, topic: 'input').catchError((_) {});
      return;
    }
    // sealed in order (sealing is async), so a click can't overtake the move before it
    _sendChain = _sendChain.then((_) async {
      final box = await k.sealJson(event, 'p2d', input: true);
      await lp.publishData(utf8.encode(box), reliable: reliable, topic: 'input');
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
    onStop();
    _listener?.dispose();
    _room?.disconnect();
    super.dispose();
  }
}

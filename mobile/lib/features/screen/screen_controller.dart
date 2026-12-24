import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:livekit_client/livekit_client.dart';

import '../../core/e2ee.dart';
import 'stream_stats.dart';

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

  /// Called once when this connection is gone for good (LiveKit gave up reconnecting, or it never connected);
  /// the owner then starts a new one.
  final VoidCallback? onLost;

  /// LiveKit is restoring a dropped connection by itself (the video may freeze for a moment).
  bool reconnecting = false;

  /// The computer's sound (a second track). [soundOn] is remembered for later streams; off also stops the
  /// download, not just the volume.
  static bool soundOn = true;
  RemoteTrackPublication? _audio;
  bool get hasAudio => _audio != null;

  Future<void> toggleSound() async {
    soundOn = !soundOn;
    final pub = _audio;
    if (pub != null) await (soundOn ? pub.enable() : pub.disable());
    _set(() {});
  }

  /// The live connection whose sound is playing, for [restoreSound].
  static ScreenController? _playing;

  /// Turn the phone's audio session back on for the computer's sound. Voice input switches the shared session
  /// off when it ends, and we manage it ourselves (setAudioSessionOptions), so nothing else would: the sound
  /// stayed silent until the next connection. Does nothing while no sound is streaming.
  static Future<void> restoreSound() async {
    if (_playing == null) return;
    try {
      // ignore: experimental_member_use
      await AudioManager.instance.setAudioSessionOptions(const AudioSessionOptions.mediaPlayback());
    } catch (_) {}
  }

  void _gotAudio(RemoteTrackPublication pub) {
    _audio = pub;
    _playing = this;
    if (!soundOn) pub.disable();
    _set(() {});
  }

  bool _lost = false;

  /// Control mode was on when this connection dropped: the next connection turns it back on.
  bool hadControl = false;

  Room? _room;
  Future<void> _sendChain = Future.value();
  EventsListener<RoomEvent>? _listener;
  VideoTrack? _track;
  VideoTrack? get track => _track;
  set track(VideoTrack? t) {
    if (identical(t, _track)) return;
    _track = t;
    _watchStats(t);
    if (t != null) {
      _noVideo?.cancel();
    } else {
      _expectVideo(); // the laptop's video went away while we're still in the room
    }
  }

  /// Connected but no video for a while: the laptop isn't in the room (it stopped streaming while this phone
  /// was offline, and LiveKit put us back into an empty room). Treat it as lost, so the owner asks again.
  static const _noVideoTimeout = Duration(seconds: 8);
  Timer? _noVideo;

  void _expectVideo() {
    if (_disposed || _lost) return;
    _noVideo?.cancel();
    _noVideo = Timer(_noVideoTimeout, () {
      if (_track == null) _gone();
    });
  }

  /// Live speed of the stream (null until the first sample, ~2 s after video starts).
  StreamStats? stats;
  bool showStats = true; // the speed readout over the video; toggled from the full-screen toolbar
  EventsListener<TrackEvent>? _statsListener;
  num? _prevLost, _prevReceived;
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

  ScreenController({required this.fetchToken, required this.mediaKey, required this.keys, this.onLost}) {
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
      // Listening only: a media session (plays through the speaker, mixes with other apps) instead of a call.
      try {
        // experimental in livekit_client 2.14 (pinned in pubspec.lock); re-check on upgrade
        // ignore: experimental_member_use
        await AudioManager.instance.setAudioSessionOptions(const AudioSessionOptions.mediaPlayback());
      } catch (_) {}
      // the laptop's key for this streaming session: LiveKit's servers relay video they cannot decode
      final kp = await BaseKeyProvider.create();
      await kp.setSharedKey(mediaKey);
      final room = Room(
          roomOptions: RoomOptions(adaptiveStream: false, dynacast: true, encryption: E2EEOptions(keyProvider: kp)));
      _listener = room.createListener()
        ..on<TrackSubscribedEvent>((e) {
          if (e.track is VideoTrack) _set(() => track = e.track as VideoTrack);
          if (e.track is RemoteAudioTrack) _gotAudio(e.publication);
        })
        ..on<TrackUnsubscribedEvent>((_) => _set(() => track = null))
        ..on<RoomReconnectingEvent>((_) => _set(() => reconnecting = true))
        ..on<RoomReconnectedEvent>((_) {
          _set(() => reconnecting = false);
          send({'t': 'hello'}); // control state may have changed meanwhile
          if (_track == null) _expectVideo();
        })
        ..on<RoomDisconnectedEvent>((_) {
          hadControl = controlOn;
          _set(() {
            track = null;
            controlOn = false;
            reconnecting = false;
          });
          _gone();
        })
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
        for (final pub in p.audioTrackPublications) {
          if (pub.track != null) _gotAudio(pub);
        }
      }
      send({'t': 'hello'}); // ask the laptop for screen size / control state
      if (_track == null) _expectVideo();
    } catch (e) {
      _set(() => error = 'Screen unavailable: $e');
      _gone();
    }
  }

  void _gone() {
    if (_disposed || _lost) return;
    _lost = true;
    onLost?.call();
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

  void toggleStats() => _set(() => showStats = !showStats);

  /// The SDK samples receiver stats every 2 s per video track; turn each sample into [stats].
  void _watchStats(VideoTrack? t) {
    _statsListener?.dispose();
    _statsListener = null;
    stats = null;
    _prevLost = _prevReceived = null;
    if (t is! RemoteVideoTrack) return;
    _statsListener = t.createListener()
      ..on<VideoReceiverStatsEvent>((e) async {
        final s = e.stats;
        final lost = s.packetsLost ?? 0, received = s.packetsReceived ?? 0;
        final dLost = _prevLost == null ? 0 : lost - _prevLost!;
        final dRecv = _prevReceived == null ? 0 : received - _prevReceived!;
        _prevLost = lost;
        _prevReceived = received;
        final ping = await _pingMs(t);
        if (!identical(t, _track)) return;
        _set(() => stats = StreamStats(
              fps: (s.framesPerSecond ?? 0).toDouble(),
              kbps: e.currentBitrate / 1000,
              width: (s.frameWidth ?? 0).toInt(),
              height: (s.frameHeight ?? 0).toInt(),
              pingMs: ping,
              lossPct: dLost + dRecv > 0 ? dLost * 100 / (dLost + dRecv) : 0,
              codec: s.mimeType?.split('/').last,
              decoder: s.decoderImplementation,
            ));
      });
  }

  /// Round trip between this phone and the LiveKit server, from the active ICE candidate pair.
  static Future<double?> _pingMs(RemoteVideoTrack t) async {
    try {
      final reports = await t.receiver?.getStats() ?? const [];
      for (final r in reports) {
        final v = r.values;
        if (r.type == 'candidate-pair' && v['state'] == 'succeeded' && v['nominated'] == true) {
          final rtt = v['currentRoundTripTime'];
          if (rtt is num && rtt > 0) return rtt * 1000;
        }
      }
    } catch (_) {}
    return null;
  }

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
    if (identical(_playing, this)) _playing = null;
    _disposed = true;
    _trustPoll?.cancel();
    _noVideo?.cancel();
    if (controlOn) setControl(false);
    _statsListener?.dispose();
    _listener?.dispose();
    _room?.disconnect();
    super.dispose();
  }
}

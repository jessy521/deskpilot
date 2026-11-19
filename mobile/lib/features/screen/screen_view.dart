import 'package:flutter/material.dart';
import 'package:livekit_client/livekit_client.dart';

/// Subscribes to the laptop's `screen` track in LiveKit room `device-<id>`.
class ScreenView extends StatefulWidget {
  final Future<Map<String, dynamic>> Function() fetchToken;
  final VoidCallback onStart; // tells the desktop to start publishing
  final VoidCallback onStop;

  const ScreenView({super.key, required this.fetchToken, required this.onStart, required this.onStop});

  @override
  State<ScreenView> createState() => _ScreenViewState();
}

class _ScreenViewState extends State<ScreenView> {
  Room? _room;
  EventsListener<RoomEvent>? _listener;
  VideoTrack? _track;
  String? _error;

  @override
  void initState() {
    super.initState();
    _connect();
  }

  Future<void> _connect() async {
    try {
      final t = await widget.fetchToken();
      final room = Room(roomOptions: const RoomOptions(adaptiveStream: true, dynacast: true));
      _listener = room.createListener()
        ..on<TrackSubscribedEvent>((e) {
          if (e.track is VideoTrack) setState(() => _track = e.track as VideoTrack);
        })
        ..on<TrackUnsubscribedEvent>((_) => setState(() => _track = null))
        ..on<RoomDisconnectedEvent>((_) => setState(() => _track = null));
      await room.connect(t['url'] as String, t['token'] as String);
      _room = room;
      // pick up a track that was already being published
      for (final p in room.remoteParticipants.values) {
        for (final pub in p.videoTrackPublications) {
          if (pub.track != null) setState(() => _track = pub.track as VideoTrack);
        }
      }
      widget.onStart();
    } catch (e) {
      setState(() => _error = 'Screen unavailable: $e');
    }
  }

  @override
  void dispose() {
    widget.onStop();
    _listener?.dispose();
    _room?.disconnect();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final Widget child;
    if (_error != null) {
      child = Text(_error!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70));
    } else if (_track == null) {
      child = const Column(mainAxisSize: MainAxisSize.min, children: [
        CircularProgressIndicator(),
        SizedBox(height: 8),
        Text('Waiting for laptop screen…', style: TextStyle(color: Colors.white70)),
      ]);
    } else {
      child = InteractiveViewer(
        maxScale: 5,
        child: VideoTrackRenderer(_track!, fit: VideoViewFit.contain),
      );
    }
    return ColoredBox(color: Colors.black, child: Center(child: child));
  }
}

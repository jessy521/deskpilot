import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:livekit_client/livekit_client.dart';

import '../../core/e2ee.dart';
import '../chat/session_controller.dart';
import 'control_screen.dart';
import 'screen_controller.dart';
import 'stream_stats.dart';

/// Small live view of the laptop screen (top of the session page), with a button
/// that opens the full-screen take-over view on the same connection.
class ScreenView extends StatefulWidget {
  final Future<Map<String, dynamic>> Function() fetchToken;
  final VoidCallback onStart; // asks the laptop to stream; it answers with this session's video key
  final VoidCallback onStop;
  final PairKeys? keys;
  final ValueListenable<String?> mediaKey;
  final String? unreachable; // why the laptop can't stream right now (offline / asleep), if known
  final VoidCallback? onWake; // turn the laptop's display on (e.g. before typing the password)
  final ValueListenable<bool>? wakeNeeded;
  final SessionController? session; // approvals show as a tile in the full-screen view

  const ScreenView(
      {super.key,
      required this.fetchToken,
      required this.onStart,
      required this.onStop,
      required this.keys,
      required this.mediaKey,
      this.unreachable,
      this.onWake,
      this.wakeNeeded,
      this.session});

  @override
  State<ScreenView> createState() => ScreenViewState();
}

class ScreenViewState extends State<ScreenView> {
  ScreenController? _c;
  String? _keyInUse;

  /// The current connection, for the full-screen view: it follows along when a dropped one is replaced.
  final ValueNotifier<ScreenController?> _current = ValueNotifier(null);

  // reconnecting after the live screen's connection was lost
  Timer? _retry;
  int _attempt = 0;

  @override
  void initState() {
    super.initState();
    widget.mediaKey.addListener(_onKey);
    if (widget.keys != null) widget.onStart();
    _onKey();
  }

  @override
  void didUpdateWidget(ScreenView oldWidget) {
    super.didUpdateWidget(oldWidget);
    // the pair key loads from secure storage a moment after this view appears: ask for the stream then
    if (oldWidget.keys == null && widget.keys != null) {
      widget.onStart();
      _onKey();
    }
  }

  /// Connect once the laptop has sent this session's video key; reconnect if a new session starts.
  void _onKey() {
    final key = widget.mediaKey.value;
    if (key == null || key == _keyInUse || widget.keys == null || !mounted) return;
    final prev = _c;
    final next = ScreenController(fetchToken: widget.fetchToken, mediaKey: key, keys: widget.keys!, onLost: _lost);
    next.addListener(() {
      if (next.track != null) _attempt = 0; // video is flowing again: next drop retries quickly
    });
    setState(() {
      _keyInUse = key;
      _c = next;
    });
    _current.value = next; // the full-screen view lets go of the old one first
    prev?.dispose();
  }

  /// The connection is gone for good (LiveKit gave up, or it couldn't connect). Ask the laptop to stream again
  /// (it restarts the stream if it had stopped) and rejoin, after 1, 2, 4… up to 10 s.
  void _lost() {
    if (!mounted) return;
    final delay = Duration(seconds: _attempt >= 4 ? 10 : 1 << _attempt);
    _attempt++;
    _retry?.cancel();
    setState(() {}); // show "Reconnecting…" while waiting
    _retry = Timer(delay, () {
      if (!mounted || widget.keys == null) return;
      _keyInUse = null; // rejoin even if the laptop is still streaming with the same key
      widget.onStart();
      _onKey(); // a new key from the laptop also lands in _onKey
    });
  }

  @override
  void dispose() {
    _retry?.cancel();
    widget.mediaKey.removeListener(_onKey);
    _c?.dispose();
    _current.dispose();
    if (widget.keys != null) widget.onStop();
    super.dispose();
  }

  /// After scanning the PC's unlock code: start using it right away.
  void reloadUnlockKey() => _c?.loadUnlockKey();

  /// Open the full-screen view; with [takeControl], control mode switches on once the screen is live.
  void openFullScreen({bool takeControl = false}) {
    if (_c == null) return;
    Navigator.of(context).push(MaterialPageRoute(
      fullscreenDialog: true,
      builder: (_) => ControlScreen(
          controller: _current,
          autoControl: takeControl,
          onWake: widget.onWake,
          wakeNeeded: widget.wakeNeeded,
          session: widget.session),
    ));
  }

  void _openFullScreen() => openFullScreen();

  Widget _status(String msg, {bool spinner = true}) => ColoredBox(
        color: Colors.black,
        child: Center(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            if (spinner) const CircularProgressIndicator(),
            if (spinner) const SizedBox(height: 8),
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 16),
              child: Text(msg, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70)),
            ),
          ]),
        ),
      );

  @override
  Widget build(BuildContext context) {
    if (widget.keys == null) return _status('This phone isn\'t paired with this laptop.', spinner: false);
    final c = _c;
    if (c == null) {
      final why = widget.unreachable;
      return why != null ? _status(why, spinner: false) : _status('Starting a secure stream…');
    }
    return ListenableBuilder(
      listenable: c,
      builder: (context, _) {
        final Widget child;
        final retrying = _retry?.isActive == true;
        if (c.track == null && widget.unreachable != null) {
          child = Text(widget.unreachable!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70));
        } else if (c.error != null && !retrying) {
          child = Text(c.error!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70));
        } else if (c.track == null) {
          child = Column(mainAxisSize: MainAxisSize.min, children: [
            const CircularProgressIndicator(),
            const SizedBox(height: 8),
            Text(retrying || c.reconnecting ? 'Reconnecting…' : 'Waiting for laptop screen…',
                style: const TextStyle(color: Colors.white70)),
          ]);
        } else {
          child = GestureDetector(
            onTap: _openFullScreen,
            child: InteractiveViewer(
              maxScale: 5,
              child: VideoTrackRenderer(c.track!, fit: VideoViewFit.contain),
            ),
          );
        }
        return ColoredBox(
          color: Colors.black,
          child: Stack(children: [
            Center(child: child),
            if (c.track != null && c.reconnecting) const _ReconnectingPill(),
            if (c.track != null && c.hasAudio)
              Positioned(
                left: 4,
                bottom: 4,
                child: IconButton.filledTonal(
                  tooltip: ScreenController.soundOn ? 'Mute the computer\'s sound' : 'Play the computer\'s sound',
                  icon: Icon(ScreenController.soundOn ? Icons.volume_up : Icons.volume_off),
                  onPressed: c.toggleSound,
                ),
              ),
            if (c.track != null && c.showStats && c.stats != null)
              Positioned(left: 6, top: 6, child: StreamStatsBadge(c.stats!)),
            if (c.track != null)
              Positioned(
                right: 4,
                bottom: 4,
                child: IconButton.filledTonal(
                  tooltip: 'Full screen & control',
                  icon: const Icon(Icons.open_in_full),
                  onPressed: _openFullScreen,
                ),
              ),
          ]),
        );
      },
    );
  }
}

/// Over a frozen picture while LiveKit restores a dropped connection by itself.
class _ReconnectingPill extends StatelessWidget {
  const _ReconnectingPill();

  @override
  Widget build(BuildContext context) => const Align(
        alignment: Alignment.topCenter,
        child: Padding(
          padding: EdgeInsets.only(top: 8),
          child: DecoratedBox(
            decoration: BoxDecoration(color: Colors.black54, borderRadius: BorderRadius.all(Radius.circular(10))),
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: 10, vertical: 4),
              child: Text('Reconnecting…', style: TextStyle(color: Colors.white, fontSize: 12)),
            ),
          ),
        ),
      );
}

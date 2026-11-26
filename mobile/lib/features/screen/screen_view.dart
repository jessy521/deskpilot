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
    setState(() {
      _keyInUse = key;
      _c = ScreenController(fetchToken: widget.fetchToken, mediaKey: key, keys: widget.keys!);
    });
    prev?.dispose();
  }

  @override
  void dispose() {
    widget.mediaKey.removeListener(_onKey);
    _c?.dispose();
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
          controller: _c!,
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
        if (c.error != null) {
          child = Text(c.error!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70));
        } else if (c.track == null && widget.unreachable != null) {
          child = Text(widget.unreachable!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70));
        } else if (c.track == null) {
          child = const Column(mainAxisSize: MainAxisSize.min, children: [
            CircularProgressIndicator(),
            SizedBox(height: 8),
            Text('Waiting for laptop screen…', style: TextStyle(color: Colors.white70)),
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

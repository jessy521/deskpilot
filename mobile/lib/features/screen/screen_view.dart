import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:livekit_client/livekit_client.dart';

import '../../core/e2ee.dart';
import 'control_screen.dart';
import 'screen_controller.dart';

/// Small live view of the laptop screen (top of the session page), with a button
/// that opens the full-screen take-over view on the same connection.
class ScreenView extends StatefulWidget {
  final Future<Map<String, dynamic>> Function() fetchToken;
  final VoidCallback onStart;
  final VoidCallback onStop;
  final DeviceKeys? keys; // end-to-end keys once set up
  final VoidCallback? onWake; // turn the laptop's display on (e.g. before typing the password)
  final ValueListenable<bool>? wakeNeeded;

  const ScreenView(
      {super.key, required this.fetchToken, required this.onStart, required this.onStop, this.keys, this.onWake, this.wakeNeeded});

  @override
  State<ScreenView> createState() => ScreenViewState();
}

class ScreenViewState extends State<ScreenView> {
  late ScreenController _c = _make();

  ScreenController _make() => ScreenController(
      fetchToken: widget.fetchToken, onStart: widget.onStart, onStop: widget.onStop, keys: widget.keys);

  @override
  void didUpdateWidget(ScreenView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.keys != widget.keys) {
      // encryption just switched on (or off): reconnect so video and input use the new keys
      final prev = _c;
      _c = _make(); // build() runs right after this
      prev.dispose();
    }
  }

  @override
  void dispose() {
    _c.dispose();
    super.dispose();
  }

  /// Open the full-screen view; with [takeControl], control mode switches on once the screen is live.
  void openFullScreen({bool takeControl = false}) {
    Navigator.of(context).push(MaterialPageRoute(
      fullscreenDialog: true,
      builder: (_) => ControlScreen(
          controller: _c, autoControl: takeControl, onWake: widget.onWake, wakeNeeded: widget.wakeNeeded),
    ));
  }

  void _openFullScreen() => openFullScreen();

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: _c,
      builder: (context, _) {
        final Widget child;
        if (_c.error != null) {
          child = Text(_c.error!, textAlign: TextAlign.center, style: const TextStyle(color: Colors.white70));
        } else if (_c.track == null) {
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
              child: VideoTrackRenderer(_c.track!, fit: VideoViewFit.contain),
            ),
          );
        }
        return ColoredBox(
          color: Colors.black,
          child: Stack(children: [
            Center(child: child),
            if (_c.track != null)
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

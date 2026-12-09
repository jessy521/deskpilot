import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:livekit_client/livekit_client.dart';

import '../../models/models.dart';
import '../approvals/approval_sheet.dart';
import '../chat/session_controller.dart';
import 'screen_controller.dart';
import 'stream_stats.dart';

/// Full-screen laptop view with take-over mode.
///
/// Control on:  tap = click · quick second tap = double-click · long-press = right-click
///              one-finger drag = mouse drag · two-finger drag = scroll
/// Zoom (only when unlocked with the lock button): pinch = zoom, two-finger drag = pan the view.
/// Control off: view only; one-finger drag pans a zoomed view.
class ControlScreen extends StatefulWidget {
  /// The live connection; replaced when the screen view reconnects after a drop (null while it does).
  final ValueListenable<ScreenController?> controller;
  final bool autoControl; // switch control on as soon as the stream is live (agent hand-over)
  final VoidCallback? onWake;
  final ValueListenable<bool>? wakeNeeded; // show Wake only while the Mac is locked or its display is off
  final SessionController? session; // the chat: its approval requests show here as a floating tile
  const ControlScreen(
      {super.key, required this.controller, this.autoControl = false, this.onWake, this.wakeNeeded, this.session});

  @override
  State<ControlScreen> createState() => _ControlScreenState();
}

enum _TwoFinger { undecided, zoom, scroll, pan }

class _ControlScreenState extends State<ControlScreen> {
  late ScreenController _c = widget.controller.value!;
  ScreenController get c => _c;

  /// The screen view reconnected: follow the new connection, and take control again if we had it.
  void _swapped() {
    final next = widget.controller.value;
    if (next == null || identical(next, _c)) return;
    final wasControlling = _c.controlOn || _c.hadControl;
    _c.removeListener(_changed);
    _c = next..addListener(_changed);
    if (wasControlling) _autoPending = true;
    _resume = wasControlling;
    _changed();
  }

  bool _resume = false; // control was on before a reconnect: switch it on again once the video is back

  // view transform (zoom/pan) applied on top of the fitted video box
  double _scale = 1;
  Offset _offset = Offset.zero;
  Size _box = Size.zero;
  Offset _boxOrigin = Offset.zero;

  // pointer tracking
  final Map<int, Offset> _pointers = {};
  Offset? _downPos;
  bool _moved = false, _dragging = false, _consumed = false, _two = false;
  Timer? _longPress;
  DateTime _lastTap = DateTime(0);
  Offset _lastTapPos = Offset.zero;
  DateTime _lastMoveSent = DateTime(0);

  // two-finger gesture
  _TwoFinger _mode = _TwoFinger.undecided;
  Offset _c0 = Offset.zero, _lastCentroid = Offset.zero, _o0 = Offset.zero;
  double _d0 = 1, _s0 = 1;

  // keyboard
  static const _sentinel = '​​';
  final _text = TextEditingController(text: _sentinel);
  final _focus = FocusNode();
  final Set<String> _mods = {};
  bool _showKeys = false;
  bool _zoomLocked = true; // pinch does nothing until unlocked, so scrolling can't zoom by accident

  @override
  void initState() {
    super.initState();
    SystemChrome.setPreferredOrientations([DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
    c.addListener(_changed);
    widget.controller.addListener(_swapped);
    widget.session?.setFullScreen(true);
    widget.session?.addListener(_changed);
    WidgetsBinding.instance.addPostFrameCallback((_) => _changed());
  }

  @override
  void dispose() {
    c.removeListener(_changed);
    widget.controller.removeListener(_swapped);
    widget.session?.removeListener(_changed);
    widget.session?.setFullScreen(false); // a request still waiting then opens as the usual sheet in the chat
    if (c.controlOn) c.setControl(false);
    _longPress?.cancel();
    _text.dispose();
    _focus.dispose();
    SystemChrome.setPreferredOrientations([]);
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
    super.dispose();
  }

  bool _autoPending = true;

  void _changed() {
    if ((widget.autoControl || _resume) && _autoPending && c.track != null && c.controlAllowed && !c.controlOn) {
      _autoPending = false;
      _resume = false;
      c.setControl(true);
    }
    setState(() {});
  }

  bool get _control => c.controlOn;

  // ---- coordinates ----
  Map<String, double> _norm(Offset areaPos) {
    final p = (areaPos - _boxOrigin - _offset) / _scale;
    return {
      'x': (p.dx / _box.width).clamp(0.0, 1.0),
      'y': (p.dy / _box.height).clamp(0.0, 1.0),
    };
  }

  Offset _clampOffset(Offset o, double s) {
    final minX = _box.width * (1 - s), minY = _box.height * (1 - s);
    return Offset(o.dx.clamp(minX, 0.0), o.dy.clamp(minY, 0.0));
  }

  // ---- pointer handling (raw events: no gesture-arena conflicts between tap/drag/pinch) ----
  void _onDown(PointerDownEvent e) {
    _pointers[e.pointer] = e.localPosition;
    if (_pointers.length == 1) {
      _downPos = e.localPosition;
      _moved = _dragging = _consumed = false;
      _longPress?.cancel();
      _longPress = Timer(const Duration(milliseconds: 550), () {
        if (_pointers.length == 1 && !_moved && _control && _downPos != null) {
          _consumed = true;
          HapticFeedback.mediumImpact();
          c.send({'t': 'click', ..._norm(_downPos!), 'b': 'right', 'n': 1});
        }
      });
    } else if (_pointers.length == 2) {
      _longPress?.cancel();
      if (_dragging) {
        c.send({'t': 'up', ..._norm(_pointers.values.first)});
        _dragging = false;
      }
      _two = true;
      _mode = _TwoFinger.undecided;
      _c0 = _lastCentroid = _centroid();
      _d0 = math.max(_spread(), 1);
      _s0 = _scale;
      _o0 = _offset;
    }
  }

  void _onMove(PointerMoveEvent e) {
    final prev = _pointers[e.pointer];
    _pointers[e.pointer] = e.localPosition;
    if (_two) {
      if (_pointers.length >= 2) _twoFingerMove();
      return;
    }
    if (_downPos == null || prev == null) return;
    if (!_moved && (e.localPosition - _downPos!).distance > 8) {
      _moved = true;
      _longPress?.cancel();
      if (_control) {
        _dragging = true;
        c.send({'t': 'down', ..._norm(_downPos!)});
      }
    }
    if (!_moved) return;
    if (_dragging) {
      final now = DateTime.now();
      if (now.difference(_lastMoveSent).inMilliseconds >= 16) {
        _lastMoveSent = now;
        c.send({'t': 'move', ..._norm(e.localPosition)}, reliable: false);
      }
    } else if (_scale > 1) {
      setState(() => _offset = _clampOffset(_offset + (e.localPosition - prev), _scale));
    }
  }

  void _twoFingerMove() {
    final cen = _centroid();
    final ratio = _spread() / _d0;
    if (_mode == _TwoFinger.undecided) {
      if (_zoomLocked) {
        if ((cen - _c0).distance > 10 && _control) _mode = _TwoFinger.scroll;
      } else if ((ratio - 1).abs() > 0.08) {
        _mode = _TwoFinger.zoom;
      } else if ((cen - _c0).distance > 10) {
        _mode = (_control && _s0 <= 1.01) ? _TwoFinger.scroll : _TwoFinger.pan;
      }
    }
    switch (_mode) {
      case _TwoFinger.zoom:
      case _TwoFinger.pan:
        final s = _mode == _TwoFinger.zoom ? (_s0 * ratio).clamp(1.0, 5.0) : _s0;
        final content = (_c0 - _boxOrigin - _o0) / _s0; // box point under the fingers at start
        setState(() {
          _scale = s;
          _offset = _clampOffset(cen - _boxOrigin - content * s, s);
        });
      case _TwoFinger.scroll:
        final d = cen - _lastCentroid;
        final k = c.screenW / math.max(_box.width, 1); // phone px → laptop px
        if (d.distance >= 2) {
          c.send({'t': 'scroll', 'dx': (d.dx * k).round(), 'dy': (d.dy * k).round()});
          _lastCentroid = cen;
        }
        return;
      case _TwoFinger.undecided:
        break;
    }
    _lastCentroid = cen;
  }

  void _onUp(PointerEvent e) {
    final pos = _pointers.remove(e.pointer) ?? e.localPosition;
    _longPress?.cancel();
    if (_two) {
      if (_pointers.isEmpty) _two = false;
      return;
    }
    if (_dragging) {
      c.send({'t': 'up', ..._norm(pos)});
      _dragging = false;
    } else if (!_moved && !_consumed && e is PointerUpEvent) {
      _tap(pos);
    }
    _downPos = null;
  }

  void _tap(Offset pos) {
    if (!_control) return;
    final now = DateTime.now();
    final isDouble = now.difference(_lastTap).inMilliseconds < 350 && (pos - _lastTapPos).distance < 30;
    HapticFeedback.selectionClick();
    // A real double-click is two clicks, the second carrying click-count 2.
    c.send({'t': 'click', ..._norm(pos), 'b': 'left', 'n': isDouble ? 2 : 1});
    _lastTap = isDouble ? DateTime(0) : now;
    _lastTapPos = pos;
  }

  Offset _centroid() {
    final ps = _pointers.values.take(2).toList();
    return (ps[0] + ps[1]) / 2;
  }

  double _spread() {
    final ps = _pointers.values.take(2).toList();
    return (ps[0] - ps[1]).distance;
  }

  // ---- keyboard ----
  void _onTyped(String v) {
    if (v.length < _sentinel.length) {
      for (var i = 0; i < _sentinel.length - v.length; i++) {
        c.send({'t': 'key', 'k': 'backspace'});
      }
    } else {
      final typed = v.replaceAll('​', '');
      if (typed.isNotEmpty) _sendTyped(typed);
    }
    _text.value = const TextEditingValue(text: _sentinel, selection: TextSelection.collapsed(offset: 2));
  }

  void _sendTyped(String s) {
    final buf = StringBuffer();
    void flush() {
      if (buf.isNotEmpty) c.send({'t': 'text', 's': buf.toString()});
      buf.clear();
    }

    for (final ch in s.characters) {
      if (ch == '\n') {
        flush();
        _key('enter');
      } else if (_mods.isNotEmpty) {
        flush();
        _key(ch.toLowerCase());
      } else {
        buf.write(ch);
      }
    }
    flush();
  }

  void _key(String k) {
    c.send({'t': 'key', 'k': k, 'mods': _mods.toList()});
    if (_mods.isNotEmpty) setState(_mods.clear);
  }

  void _toggleKeyboard() {
    if (_focus.hasFocus) {
      _focus.unfocus();
      setState(() => _showKeys = false);
    } else {
      _focus.requestFocus();
      setState(() => _showKeys = true);
    }
  }

  // ---- UI ----
  @override
  Widget build(BuildContext context) {
    final track = c.track;
    return Scaffold(
      backgroundColor: Colors.black,
      body: Stack(children: [
        Row(children: [
          SafeArea(right: false, child: _toolbar()),
          Expanded(
            child: LayoutBuilder(builder: (context, cons) {
              final aw = cons.maxWidth, ah = cons.maxHeight;
              final bw = math.min(aw, ah * c.aspect);
              _box = Size(bw, bw / c.aspect);
              _boxOrigin = Offset((aw - _box.width) / 2, (ah - _box.height) / 2);
              return ClipRect(
                child: Listener(
                  behavior: HitTestBehavior.opaque,
                  onPointerDown: _onDown,
                  onPointerMove: _onMove,
                  onPointerUp: _onUp,
                  onPointerCancel: _onUp,
                  child: Stack(children: [
                    Positioned(
                      left: _boxOrigin.dx,
                      top: _boxOrigin.dy,
                      width: _box.width,
                      height: _box.height,
                      child: Transform(
                        transform: Matrix4.identity()
                          ..translateByDouble(_offset.dx, _offset.dy, 0, 1)
                          ..scaleByDouble(_scale, _scale, 1, 1),
                        child: track == null
                            ? const Center(child: CircularProgressIndicator())
                            : VideoTrackRenderer(track, fit: VideoViewFit.contain),
                      ),
                    ),
                  ]),
                ),
              );
            }),
          ),
        ]),
        // hidden text field that drives the phone keyboard
        Positioned(
          left: 0,
          bottom: 0,
          width: 1,
          height: 1,
          child: Opacity(
            opacity: 0,
            child: TextField(
              controller: _text,
              focusNode: _focus,
              autocorrect: false,
              enableSuggestions: false,
              keyboardType: TextInputType.multiline,
              maxLines: null,
              onChanged: _onTyped,
            ),
          ),
        ),
        if (track != null && c.showStats && c.stats != null)
          Positioned(
              top: 0,
              right: 0,
              child: SafeArea(child: Padding(padding: const EdgeInsets.all(6), child: StreamStatsBadge(c.stats!)))),
        if (_showKeys) Positioned(left: 0, right: 0, bottom: 0, child: SafeArea(top: false, child: _keysRow())),
        if (widget.session?.pendingApproval case final req?)
          Positioned(
              top: 0, left: 0, right: 0, child: SafeArea(bottom: false, child: _ApprovalTile(req, widget.session!))),
      ]),
    );
  }

  /// What to say while a Windows PC is locked (null when not locked or when typing on it works).
  String? get _lockHint {
    if (!c.locked || c.canUnlock) return null;
    if (!c.unlockOn) {
      return 'This PC is locked. Windows only lets you unlock it at the PC, unless you turn on Allow '
          'unlocking from my phone in the Lapwing menu by its clock.';
    }
    return 'This PC is locked. To type your PIN from here, scan its unlock code: '
        '⋯ → Unlock from phone (the PC shows the code in Lapwing → Allow unlocking from my phone).';
  }

  Widget _toolbar() {
    final warn = !c.controlAllowed
        ? 'Remote control is turned off in the laptop settings (remote_control in ~/.deskpilot/config.yaml).'
        : (_control && !c.trusted)
            ? 'Clicks and typing are blocked until you allow Lapwing on your Mac: System Settings → '
                'Privacy & Security → Accessibility → switch on Lapwing. If it is already on, quit and '
                'reopen Lapwing from its menu bar icon.'
            : _lockHint;
    return SizedBox(
      width: 60,
      child: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Column(children: [
          _roundButton(Icons.close, 'Close', () => Navigator.of(context).pop()),
          _gap,
          _roundButton(
            _control ? Icons.touch_app : Icons.visibility,
            _control ? 'Controlling — tap to stop' : 'Take control',
            c.controlAllowed ? () => c.setControl(!_control) : null,
            color: _control ? Colors.redAccent : null,
          ),
          if (_control) ...[_gap, _roundButton(Icons.keyboard, 'Keyboard', _toggleKeyboard, active: _showKeys)],
          if (widget.onWake != null && widget.wakeNeeded != null)
            ValueListenableBuilder<bool>(
              valueListenable: widget.wakeNeeded!,
              builder: (_, needed, __) => needed
                  ? Column(children: [_gap, _roundButton(Icons.light_mode, 'Wake screen', widget.onWake)])
                  : const SizedBox.shrink(),
            ),
          _gap,
          _roundButton(
            _zoomLocked ? Icons.lock : Icons.lock_open,
            _zoomLocked ? 'Zoom locked — tap to allow pinch zoom' : 'Zoom unlocked — tap to lock',
            () => setState(() => _zoomLocked = !_zoomLocked),
            active: !_zoomLocked,
          ),
          if (_scale > 1.01) ...[
            _gap,
            _roundButton(
                Icons.fit_screen,
                'Fit to screen',
                () => setState(() {
                      _scale = 1;
                      _offset = Offset.zero;
                    })),
          ],
          if (c.hasAudio) ...[
            _gap,
            _roundButton(ScreenController.soundOn ? Icons.volume_up : Icons.volume_off,
                ScreenController.soundOn ? 'Mute the computer\'s sound' : 'Play the computer\'s sound', c.toggleSound,
                active: ScreenController.soundOn),
          ],
          if (widget.session != null) ...[_gap, _roundButton(Icons.content_paste, 'Clipboard', _clipboardMenu)],
          if (widget.session case final s? when s.curtainAllowed && (s.curtainAvailable || s.curtainOn)) ...[
            _gap,
            _roundButton(
              s.curtainOn ? Icons.visibility_off : Icons.privacy_tip_outlined,
              s.curtainOn
                  ? 'Curtain on: the laptop\'s screen is black and its keyboard is blocked. Tap to show it again'
                  : 'Privacy curtain: black out the laptop\'s own screen and block its keyboard and mouse',
              () => s.setCurtain(!s.curtainOn),
              active: s.curtainOn,
            ),
          ],
          _gap,
          _roundButton(Icons.speed, c.showStats ? 'Hide stream speed' : 'Show stream speed', c.toggleStats,
              active: c.showStats),
          if (warn != null) ...[
            _gap,
            _roundButton(Icons.warning_amber_rounded, 'Needs attention', () => _explain(warn),
                color: Colors.amber.shade800),
          ],
        ]),
      ),
    );
  }

  static const _gap = SizedBox(height: 10);

  /// Clipboard between this phone and the laptop (text), in either direction.
  void _clipboardMenu() {
    final s = widget.session;
    if (s == null) return;
    showModalBottomSheet<void>(
      context: context,
      showDragHandle: true,
      builder: (ctx) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(
            leading: const Icon(Icons.content_paste_go),
            title: const Text('Paste my phone\'s clipboard here'),
            subtitle: const Text('Puts it on the laptop\'s clipboard and pastes it where the cursor is'),
            onTap: () {
              Navigator.pop(ctx);
              s.sendClipboard(paste: true);
            },
          ),
          ListTile(
            leading: const Icon(Icons.upload),
            title: const Text('Send my clipboard to the laptop'),
            subtitle: const Text('Just copy it there; paste it yourself'),
            onTap: () {
              Navigator.pop(ctx);
              s.sendClipboard();
            },
          ),
          ListTile(
            leading: const Icon(Icons.content_copy),
            title: const Text('Copy the laptop\'s clipboard to my phone'),
            subtitle: const Text('Then paste it anywhere on your phone'),
            onTap: () {
              Navigator.pop(ctx);
              s.fetchClipboard();
            },
          ),
        ]),
      ),
    );
  }

  void _explain(String msg) {
    ScaffoldMessenger.of(context)
      ..hideCurrentSnackBar()
      ..showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 8)));
  }

  Widget _roundButton(IconData icon, String tip, VoidCallback? onTap, {Color? color, bool active = false}) =>
      IconButton.filled(
        style: IconButton.styleFrom(
          backgroundColor: color ?? (active ? Colors.blueAccent : Colors.white24),
          foregroundColor: Colors.white,
        ),
        tooltip: tip,
        icon: Icon(icon),
        onPressed: onTap,
      );

  Widget _keysRow() {
    Widget key(String label, String k) => _KeyChip(label: label, onTap: () => _key(k));
    Widget mod(String label, String m) => _KeyChip(
          label: label,
          selected: _mods.contains(m),
          onTap: () => setState(() => _mods.contains(m) ? _mods.remove(m) : _mods.add(m)),
        );
    return Container(
      color: Colors.black87,
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          mod('⌘', 'cmd'),
          mod('⌥', 'alt'),
          mod('⌃', 'ctrl'),
          mod('⇧', 'shift'),
          key('esc', 'escape'),
          key('tab', 'tab'),
          key('⌫', 'backspace'),
          key('⏎', 'enter'),
          key('←', 'left'),
          key('↑', 'up'),
          key('↓', 'down'),
          key('→', 'right'),
          key('del', 'delete'),
          key('home', 'home'),
          key('end', 'end'),
        ]),
      ),
    );
  }
}

class _KeyChip extends StatelessWidget {
  final String label;
  final VoidCallback onTap;
  final bool selected;
  const _KeyChip({required this.label, required this.onTap, this.selected = false});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(horizontal: 3),
        child: Material(
          color: selected ? Colors.blueAccent : Colors.white24,
          borderRadius: BorderRadius.circular(6),
          child: InkWell(
            borderRadius: BorderRadius.circular(6),
            onTap: onTap,
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Text(label, style: const TextStyle(color: Colors.white, fontSize: 15)),
            ),
          ),
        ),
      );
}

/// An approval request shown over the full-screen view: what's asked, and Deny / Approve right here, so the
/// screen stays visible and nothing covers the buttons. Details opens the full card (it scrolls).
class _ApprovalTile extends StatelessWidget {
  final ApprovalRequest req;
  final SessionController session;
  const _ApprovalTile(this.req, this.session);

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final high = req.risk == 'high';
    final explained = req.reason.isNotEmpty && !req.reason.startsWith('Agent wants to run');
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: Card(
          margin: const EdgeInsets.all(8),
          color: scheme.surfaceContainerHigh.withValues(alpha: 0.96),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 8, 8),
            child: Row(children: [
              Icon(high ? Icons.warning_amber : Icons.help_outline, color: high ? scheme.error : scheme.primary),
              const SizedBox(width: 10),
              Expanded(
                child: Text(explained ? req.reason : 'Allow ${req.name}?',
                    maxLines: 2, overflow: TextOverflow.ellipsis, style: Theme.of(context).textTheme.bodyMedium),
              ),
              TextButton(
                onPressed: () async {
                  final res = await showApprovalSheet(context, req);
                  if (res != null && session.pendingApproval?.callId == req.callId) {
                    session.respondApproval(res.$1, remember: res.$2);
                  }
                },
                child: const Text('Details'),
              ),
              TextButton(onPressed: () => session.respondApproval(false), child: const Text('Deny')),
              const SizedBox(width: 4),
              FilledButton(onPressed: () => session.respondApproval(true), child: const Text('Approve')),
            ]),
          ),
        ),
      ),
    );
  }
}

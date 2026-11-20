import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/api_client.dart';
import '../../models/models.dart';
import '../approvals/approval_sheet.dart';
import '../screen/screen_view.dart';
import 'chat_view.dart';
import 'session_controller.dart';

/// Split view: live laptop screen on top, chat below.
class SessionScreen extends StatelessWidget {
  final Device device;
  const SessionScreen({super.key, required this.device});

  @override
  Widget build(BuildContext context) {
    final api = context.read<ApiClient>();
    return ChangeNotifierProvider(
      create: (_) => SessionController(deviceId: device.id, token: api.token!),
      child: _SessionBody(device: device),
    );
  }
}

class _SessionBody extends StatefulWidget {
  final Device device;
  const _SessionBody({required this.device});

  @override
  State<_SessionBody> createState() => _SessionBodyState();
}

class _SessionBodyState extends State<_SessionBody> {
  bool _showScreen = true;
  String? _shownApproval;
  int _shownNotice = 0;

  void _maybeShowNotice(SessionController s) {
    if (s.noticeSeq == _shownNotice || s.notice == null) return;
    _shownNotice = s.noticeSeq;
    final msg = s.notice!;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar() // tapping again replaces the notice instead of stacking
        ..showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 3)));
    });
  }
  final _screenKey = GlobalKey<ScreenViewState>();

  void _takeControl() {
    if (!_showScreen) setState(() => _showScreen = true);
    WidgetsBinding.instance.addPostFrameCallback((_) => _screenKey.currentState?.openFullScreen(takeControl: true));
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<SessionController>();
    final api = context.read<ApiClient>();
    s.onTakeControl = _takeControl;
    _maybeShowApproval(s);
    _maybeShowNotice(s);

    return Scaffold(
      appBar: AppBar(
        title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(widget.device.name),
          Text(_statusLine(s), style: Theme.of(context).textTheme.labelSmall),
        ]),
        actions: [
          IconButton(
            tooltip: _showScreen ? 'Hide screen' : 'Show screen',
            icon: Icon(_showScreen ? Icons.videocam : Icons.videocam_off),
            onPressed: () => setState(() => _showScreen = !_showScreen),
          ),
          if (s.busy) IconButton(tooltip: 'Stop', icon: const Icon(Icons.stop_circle), onPressed: s.cancel),
          PopupMenuButton<String>(
            tooltip: 'Laptop',
            onOpened: s.refreshLaptopState,
            onSelected: (v) async {
              if (v == 'wake') s.wakeLaptop();
              if (v == 'lock' && await _confirmLock(context)) s.lockLaptop();
            },
            itemBuilder: (_) => [
              // Wake only when it does something: locked, or display off
              if (s.wakeNeeded.value)
                const PopupMenuItem(
                    value: 'wake', child: ListTile(leading: Icon(Icons.light_mode), title: Text('Wake screen'))),
              if (s.laptopLocked == true)
                const PopupMenuItem(
                    enabled: false, child: ListTile(leading: Icon(Icons.lock), title: Text('Laptop is locked')))
              else
                const PopupMenuItem(
                    value: 'lock', child: ListTile(leading: Icon(Icons.lock), title: Text('Lock laptop'))),
            ],
          ),
        ],
      ),
      body: Column(children: [
        if (_showScreen)
          AspectRatio(
            aspectRatio: 16 / 10,
            child: ScreenView(
              key: _screenKey,
              fetchToken: () => api.liveKitToken(widget.device.id),
              onStart: s.startStream,
              onStop: s.stopStream,
              keys: s.keys,
              onWake: s.wakeLaptop,
              wakeNeeded: s.wakeNeeded,
            ),
          ),
        _SecureBanner(s),
        if (s.busy) const LinearProgressIndicator(minHeight: 2),
        const Expanded(child: ChatView()),
      ]),
    );
  }

  Future<bool> _confirmLock(BuildContext context) async =>
      await showDialog<bool>(
        context: context,
        builder: (c) => AlertDialog(
          title: const Text('Lock your laptop?'),
          content: const Text('To unlock it remotely you\'ll need to type your Mac password yourself in '
              'Take control. DeskPilot never stores it.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Lock')),
          ],
        ),
      ) ??
      false;

  String _statusLine(SessionController s) {
    if (!s.connected) return 'Connecting…';
    if (!s.deviceOnline) return 'Laptop offline';
    final lock = s.secure == Secure.ready ? '🔒 ' : '';
    return lock +
        switch (s.agentState) {
          'thinking' => 'Thinking…',
          'running_tool' => 'Running ${s.agentDetail ?? 'tool'}…',
          'waiting_approval' => 'Waiting for your approval',
          _ => s.secure == Secure.ready ? 'Online · end-to-end encrypted' : 'Online',
        };
  }

  void _maybeShowApproval(SessionController s) {
    final req = s.pendingApproval;
    if (req == null || req.callId == _shownApproval) return;
    _shownApproval = req.callId;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final res = await showApprovalSheet(context, req);
      s.respondApproval(res?.$1 ?? false, remember: res?.$2 ?? false);
    });
  }
}

/// Encryption status and the one-time setup (confirm the same code on the Mac).
class _SecureBanner extends StatelessWidget {
  final SessionController s;
  const _SecureBanner(this.s);

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final text = Theme.of(context).textTheme;
    Widget bar(IconData icon, String msg, {String? action, VoidCallback? onTap, Color? color}) => Material(
          color: color ?? scheme.surfaceContainerHigh,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
            child: Row(children: [
              Icon(icon, size: 18),
              const SizedBox(width: 8),
              Expanded(child: Text(msg, style: text.bodySmall)),
              if (action != null) TextButton(onPressed: onTap, child: Text(action)),
            ]),
          ),
        );

    switch (s.secure) {
      case Secure.loading:
      case Secure.ready:
        return const SizedBox.shrink();
      case Secure.off:
        return bar(Icons.lock_open, 'Not end-to-end encrypted. Set it up once while you\'re at your Mac.',
            action: 'Secure', onTap: s.startSecureSetup);
      case Secure.required:
        return bar(Icons.lock, 'This laptop only accepts encrypted connections. At your Mac, tap Set up.',
            action: 'Set up', onTap: s.startSecureSetup, color: scheme.errorContainer);
      case Secure.denied:
        return bar(Icons.gpp_bad, 'Your Mac didn\'t approve (${s.setupError ?? 'declined'}).',
            action: 'Try again', onTap: s.startSecureSetup, color: scheme.errorContainer);
      case Secure.settingUp:
        final code = s.setupCode;
        return Material(
          color: scheme.primaryContainer,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 8, 12),
            child: Row(children: [
              Expanded(
                child: code == null
                    ? const Row(children: [
                        SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                        SizedBox(width: 10),
                        Text('Contacting your Mac…'),
                      ])
                    : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                        Text('On your Mac, click Allow only if it shows:', style: text.bodySmall),
                        const SizedBox(height: 4),
                        Text('${code.substring(0, 3)} ${code.substring(3)}',
                            style: text.headlineMedium?.copyWith(fontWeight: FontWeight.bold, letterSpacing: 4)),
                        Text('If the numbers differ, click Deny.', style: text.bodySmall),
                      ]),
              ),
              TextButton(onPressed: s.cancelSecureSetup, child: const Text('Cancel')),
            ]),
          ),
        );
    }
  }
}

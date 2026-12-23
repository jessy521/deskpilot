import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/api_client.dart';
import '../../models/models.dart';
import '../approvals/approval_sheet.dart';
import '../models/model_sheet.dart';
import '../pairing/pair_sheet.dart';
import '../pairing/unlock_scan.dart';
import '../permissions/permissions_sheet.dart';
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

  Future<void> _scanUnlockCode() async {
    final ok = await Navigator.of(context).push<bool>(
        MaterialPageRoute(builder: (_) => UnlockScanScreen(deviceId: widget.device.id, pcName: widget.device.name)));
    if (ok != true || !mounted) return;
    _screenKey.currentState?.reloadUnlockKey();
    ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
        content: Text('Done. When this PC is locked, Take control types on its lock screen: '
            'enter your PIN yourself.'),
        duration: Duration(seconds: 6)));
  }

  void _takeControl() {
    final s = context.read<SessionController>();
    if (!s.policy.allows('take_over')) {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(
          content: Text('This phone\'s permission rules don\'t allow controlling the laptop. See Permissions.')));
      return;
    }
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
        centerTitle: false, // iOS centres titles by default; keep name + status left like the list
        title: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(widget.device.name),
          Text(_statusLine(s), style: Theme.of(context).textTheme.labelSmall),
        ]),
        actions: [
          if (s.secure != Secure.notPaired)
            IconButton(
              tooltip: _showScreen ? 'Hide screen' : 'Show screen',
              icon: Icon(_showScreen ? Icons.videocam : Icons.videocam_off),
              onPressed: () => setState(() => _showScreen = !_showScreen),
            ),
          if (s.secure != Secure.notPaired) // Lock/Wake would be refused by the laptop anyway
            PopupMenuButton<String>(
              tooltip: 'Laptop',
              onOpened: s.refreshLaptopState,
              onSelected: (v) async {
                if (v == 'wake') s.wakeLaptop();
                if (v == 'wake_sleep') s.wakeFromSleep();
                if (v == 'lock' && await _confirmLock(context)) s.lockLaptop();
                if (v == 'unlock') _scanUnlockCode();
                if (v == 'clip_send') s.sendClipboard();
                if (v == 'clip_get') s.fetchClipboard();
                if (v == 'rules' && context.mounted) showPermissions(context, s);
                if (v == 'model' && context.mounted) showModelSheet(context, s);
              },
              itemBuilder: (_) => [
                // Asleep: the backend passes a wake request on at the laptop's next check-in
                if (!s.deviceOnline && s.sleep.asleep)
                  PopupMenuItem(
                      value: 'wake_sleep',
                      enabled: !s.sleep.waking(DateTime.now()),
                      child: ListTile(
                          leading: const Icon(Icons.bedtime),
                          title: Text(s.sleep.waking(DateTime.now()) ? 'Waking…' : 'Wake laptop'),
                          subtitle: Text(s.sleep.label(DateTime.now()))))
                // Offline, or not answering: nothing the phone can do
                else if (!s.deviceOnline || s.responding == false)
                  const PopupMenuItem(
                      enabled: false,
                      child: ListTile(
                          leading: Icon(Icons.bedtime),
                          title: Text('Laptop isn\'t responding'),
                          subtitle: Text('It\'s probably asleep. Wake it on the laptop itself.')))
                else ...[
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
                  const PopupMenuItem(
                      value: 'clip_send',
                      child:
                          ListTile(leading: Icon(Icons.content_paste_go), title: Text('Send my clipboard to laptop'))),
                  const PopupMenuItem(
                      value: 'clip_get',
                      child:
                          ListTile(leading: Icon(Icons.content_copy), title: Text('Copy laptop clipboard to phone'))),
                ],
                PopupMenuItem(
                    value: 'model',
                    child: ListTile(
                        leading: const Icon(Icons.auto_awesome),
                        title: const Text('AI model'),
                        subtitle: Text(!s.models.known
                            ? 'Set on the laptop'
                            : s.models.cloud
                                ? s.models.mainLabel
                                : 'None set up yet'))),
                PopupMenuItem(
                    value: 'rules',
                    child: ListTile(
                        leading: Icon(s.policy.paused ? Icons.pause_circle : Icons.shield_outlined),
                        title: const Text('Permissions'),
                        subtitle: Text(s.policy.summary))),
                // Windows only lets a system service type on its lock screen: set that up once per PC
                if (widget.device.os == 'windows')
                  const PopupMenuItem(
                      value: 'unlock',
                      child: ListTile(
                          leading: Icon(Icons.lock_open),
                          title: Text('Unlock from phone…'),
                          subtitle: Text('Scan the code from the PC'))),
              ],
            ),
        ],
      ),
      body: s.secure == Secure.notPaired
          ? _NotPaired(s)
          : Column(children: [
              if (_showScreen && s.secure != Secure.notPaired)
                AspectRatio(
                  aspectRatio: 16 / 10,
                  child: ScreenView(
                    key: _screenKey,
                    session: s,
                    fetchToken: () => api.liveKitToken(widget.device.id),
                    onStart: s.startStream,
                    onStop: s.stopStream,
                    keys: s.keys,
                    mediaKey: s.mediaKey,
                    onWake: s.wakeLaptop,
                    unreachable: !s.deviceOnline
                        ? (s.sleep.asleep ? 'Your laptop is asleep. Tap Wake above.' : 'Your laptop is offline.')
                        : s.responding == false
                            ? 'Your laptop isn\'t responding. It\'s probably asleep: open the lid or press a key on '
                                'it. The screen appears by itself once it\'s awake.'
                            : null,
                    wakeNeeded: s.wakeNeeded,
                  ),
                ),
              if (!s.deviceOnline && (s.sleep.asleep || s.wakeError != null)) _SleepBanner(s),
              if (s.policy.paused) _PausedBanner(s),
              if (s.models.known && !s.models.cloud) _NoModelBanner(s),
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
              'Take control. Lapwing never stores it.'),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Lock')),
          ],
        ),
      ) ??
      false;

  String _statusLine(SessionController s) {
    if (!s.connected) return 'Connecting…';
    if (!s.deviceOnline && s.sleep.waking(DateTime.now())) return 'Waking…';
    if (!s.deviceOnline && s.sleep.asleep) return s.sleep.label(DateTime.now());
    if (!s.deviceOnline) return 'Laptop offline';
    if (s.secure == Secure.notPaired) return 'Not paired with this phone';
    if (s.responding == false) return 'Not responding · it may be asleep';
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
    // While full screen is open, it shows the request as a floating tile; the sheet waits until it closes.
    if (req == null || req.callId == _shownApproval || s.fullScreenOpen) return;
    _shownApproval = req.callId;
    WidgetsBinding.instance.addPostFrameCallback((_) async {
      final res = await showApprovalSheet(context, req);
      s.respondApproval(res?.$1 ?? false, remember: res?.$2 ?? false);
    });
  }
}

/// Shown only when this phone can't talk to the laptop: it needs the laptop's QR code first.
/// Shown instead of the chat when the laptop doesn't know this phone (it was disconnected on the
/// laptop): nothing can be sent until it's paired again, so there's no message box.
class _NotPaired extends StatelessWidget {
  final SessionController s;
  const _NotPaired(this.s);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return SafeArea(
      child: Center(
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            Icon(Icons.link_off, size: 56, color: theme.colorScheme.error),
            const SizedBox(height: 16),
            Text('Not paired', style: theme.textTheme.titleLarge),
            const SizedBox(height: 8),
            Text(
              'This phone was disconnected from this laptop. To use it again, open the Lapwing menu on '
              'the laptop, choose Pair a phone, and scan the code it shows.',
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium,
            ),
            const SizedBox(height: 24),
            FilledButton.icon(
              icon: const Icon(Icons.qr_code_scanner),
              label: const Text('Scan pairing code'),
              onPressed: () async {
                final name =
                    await Navigator.of(context).push<String>(MaterialPageRoute(builder: (_) => const PairScreen()));
                if (name != null) await s.reloadKeys();
              },
            ),
          ]),
        ),
      ),
    );
  }
}

/// Shown while the laptop is asleep: when it went to sleep, a Wake button, and how waking is going.
/// The laptop paused this phone after repeated blocked actions: only someone there can resume it.
class _PausedBanner extends StatelessWidget {
  final SessionController s;
  const _PausedBanner(this.s);

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    return Material(
      color: scheme.errorContainer,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 10, 12, 10),
        child: Row(children: [
          Icon(Icons.pause_circle, color: scheme.onErrorContainer),
          const SizedBox(width: 12),
          Expanded(
              child: Text('Paused by the laptop\'s permission rules after repeated blocked actions.',
                  style: TextStyle(color: scheme.onErrorContainer))),
          TextButton(onPressed: () => showPermissions(context, s), child: const Text('Details')),
        ]),
      ),
    );
  }
}

class _SleepBanner extends StatelessWidget {
  final SessionController s;
  const _SleepBanner(this.s);

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final scheme = Theme.of(context).colorScheme;
    final sleep = s.sleep;
    final String text;
    Widget? action;
    if (s.wakeError != null) {
      text = s.wakeError!;
    } else if (sleep.waking(now)) {
      text = 'Waking… Your laptop checks in every minute or two while asleep (less often after a long sleep), '
          'and wakes up then. This page connects by itself.';
      action = const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2));
    } else if (sleep.wakeFailed(now)) {
      text = 'Your laptop didn\'t wake. After a few hours asleep on battery it stops checking in: open its lid '
          'or plug it in. "Stay reachable while charging" in its menu bar keeps it awake on the charger.';
      action = FilledButton.tonal(onPressed: s.wakeFromSleep, child: const Text('Try again'));
    } else {
      text = '${sleep.label(now)}.';
      action = FilledButton(onPressed: s.wakeFromSleep, child: const Text('Wake'));
    }
    return Material(
      color: scheme.secondaryContainer,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 10, 12, 10),
        child: Row(children: [
          Icon(s.wakeError != null ? Icons.power_off : Icons.bedtime, color: scheme.onSecondaryContainer),
          const SizedBox(width: 12),
          Expanded(child: Text(text, style: TextStyle(color: scheme.onSecondaryContainer))),
          if (action != null) ...[const SizedBox(width: 12), action],
        ]),
      ),
    );
  }
}


/// No AI model with a key on the laptop: chat can't work until one is added there.
class _NoModelBanner extends StatelessWidget {
  final SessionController s;
  const _NoModelBanner(this.s);

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Material(
      color: cs.errorContainer,
      child: ListTile(
        dense: true,
        leading: Icon(Icons.key_off, color: cs.onErrorContainer),
        title: Text('No AI model is set up on the laptop', style: TextStyle(color: cs.onErrorContainer)),
        subtitle: Text(s.models.hint, style: TextStyle(color: cs.onErrorContainer)),
        onTap: () => showModelSheet(context, s),
      ),
    );
  }
}

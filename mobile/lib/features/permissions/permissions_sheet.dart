import 'package:flutter/material.dart';

import '../../models/policy_state.dart';
import '../chat/session_controller.dart';

/// What this phone may see and use on the laptop. Read-only: the rules are set and enforced on the
/// laptop (Lapwing → Permissions), never from the phone.
Future<void> showPermissions(BuildContext context, SessionController s) => showModalBottomSheet(
      context: context,
      showDragHandle: true,
      isScrollControlled: true,
      builder: (_) => ListenableBuilder(listenable: s, builder: (ctx, _) => _PermissionsSheet(s)),
    );

class _PermissionsSheet extends StatelessWidget {
  final SessionController s;
  const _PermissionsSheet(this.s);

  @override
  Widget build(BuildContext context) {
    final p = s.policy;
    final text = Theme.of(context).textTheme;
    final scheme = Theme.of(context).colorScheme;
    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.sizeOf(context).height * 0.85),
        child: ListView(shrinkWrap: true, padding: const EdgeInsets.fromLTRB(16, 0, 16, 16), children: [
          Text('Permissions on this laptop', style: text.titleLarge),
          const SizedBox(height: 4),
          Text(
              p.paused
                  ? 'Paused. Nothing from this phone reaches the laptop until someone there resumes it.'
                  : p.fullAccess
                      ? 'Full access: every folder and app.'
                      : '${p.summary}. Set on the laptop; only someone there can give this phone more access.',
              style: text.bodyMedium?.copyWith(color: scheme.onSurfaceVariant)),
          if (p.paused && p.pausedReason.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(p.pausedReason, style: text.bodySmall?.copyWith(color: scheme.error)),
          ],
          if (!p.fullAccess && !p.paused) ...[
            const SizedBox(height: 12),
            Text('Folders', style: text.titleSmall),
            if (p.folders.isEmpty) const ListTile(contentPadding: EdgeInsets.zero, title: Text('None')),
            for (final e in p.folders.entries)
              ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.folder_outlined),
                  title: Text(e.key == '~' ? 'Home folder' : e.key),
                  trailing: Text('${PolicyState.folderLevels[e.value.level] ?? e.value.level}'
                      '${e.value.delete ? ' + delete' : ''}')),
            const SizedBox(height: 8),
            Text('Apps', style: text.titleSmall),
            for (final e in p.apps.entries)
              ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.apps),
                  title: Text(e.value.name.isNotEmpty ? e.value.name : e.key),
                  trailing: Text(PolicyState.appLevels[e.value.level] ?? e.value.level)),
            ListTile(
                dense: true,
                contentPadding: EdgeInsets.zero,
                leading: const Icon(Icons.apps_outlined),
                title: const Text('Other apps'),
                trailing: Text(PolicyState.appLevels[p.appsDefault] ?? p.appsDefault)),
            Text('Other folders and apps are hidden from this phone.',
                style: text.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
          ],
          const SizedBox(height: 16),
          _Can(p),
          const SizedBox(height: 12),
          Text('Only someone at the laptop can change these, in Lapwing → Permissions.',
              style: text.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
        ]),
      ),
    );
  }
}

/// What this phone can do right now, in plain words.
class _Can extends StatelessWidget {
  final PolicyState p;
  const _Can(this.p);

  @override
  Widget build(BuildContext context) {
    Widget line(String what, bool ok) => ListTile(
        dense: true,
        contentPadding: EdgeInsets.zero,
        leading: Icon(ok ? Icons.check_circle : Icons.block,
            color: ok ? Colors.green : Theme.of(context).colorScheme.error),
        title: Text(what));
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('This phone can', style: Theme.of(context).textTheme.titleSmall),
      line('Chat with the agent', p.allows('chat')),
      line('Watch the screen', p.allows('watch')),
      line('Take control (tap and type)', p.allows('take_over')),
      line('Send files to the laptop', p.allows('send_files')),
      line('Run commands and scripts', p.allows('shell')),
    ]);
  }
}

import 'package:flutter/material.dart';

import '../../models/policy_state.dart';
import '../chat/session_controller.dart';

/// What this phone may see and use on the laptop, and asking for a change. The rules are set and
/// enforced on the laptop: a stricter preset applies at once, more access waits for someone there.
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
          if (p.pending.isNotEmpty) ...[
            const SizedBox(height: 12),
            for (final r in p.pending)
              ListTile(
                  contentPadding: EdgeInsets.zero,
                  leading: const Icon(Icons.hourglass_top),
                  title: const Text('Waiting for the laptop'),
                  subtitle: Text(r.changes.join(', '))),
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
          if (p.paused)
            FilledButton.icon(
                onPressed: () => _ask(context, resume: true),
                icon: const Icon(Icons.play_arrow),
                label: const Text('Ask the laptop to resume'))
          else
            OutlinedButton.icon(
                onPressed: () => _ask(context),
                icon: const Icon(Icons.tune),
                label: const Text('Ask for different access…')),
        ]),
      ),
    );
  }

  Future<void> _ask(BuildContext context, {bool resume = false}) async {
    final note = TextEditingController();
    var preset = s.policy.fullAccess ? 'owner' : s.policy.preset;
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) => AlertDialog(
          title: Text(resume ? 'Ask to resume' : 'Ask for different access'),
          content: SingleChildScrollView(
            child: Column(mainAxisSize: MainAxisSize.min, children: [
              if (!resume)
                RadioGroup<String>(
                  groupValue: preset,
                  onChanged: (v) => set(() => preset = v ?? preset),
                  child: Column(children: [
                    for (final k in s.policy.presets)
                      RadioListTile<String>(
                          value: k,
                          contentPadding: EdgeInsets.zero,
                          title: Text(PolicyState.presetNames[k] ?? k),
                          subtitle: Text(PolicyState.presetHelp[k] ?? '')),
                  ]),
                ),
              TextField(
                  controller: note,
                  maxLength: 300,
                  decoration: const InputDecoration(labelText: 'Why (shown on the laptop)')),
              Text('Less access applies now. More access waits until someone at the laptop approves it.',
                  style: Theme.of(c).textTheme.bodySmall),
            ]),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Send')),
          ],
        ),
      ),
    );
    if (ok == true) s.requestPolicy(preset: resume ? null : preset, resume: resume, note: note.text.trim());
    note.dispose();
  }
}

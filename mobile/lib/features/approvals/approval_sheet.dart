import 'dart:convert';

import 'package:flutter/material.dart';

import '../../models/models.dart';

/// Returns (approved, remember) or null if dismissed (treated as deny).
Future<(bool, bool)?> showApprovalSheet(BuildContext context, ApprovalRequest req) {
  return showModalBottomSheet<(bool, bool)>(
    context: context,
    isDismissible: false,
    isScrollControlled: true,
    builder: (_) => _ApprovalSheet(req: req),
  );
}

class _ApprovalSheet extends StatefulWidget {
  final ApprovalRequest req;
  const _ApprovalSheet({required this.req});

  @override
  State<_ApprovalSheet> createState() => _ApprovalSheetState();
}

class _ApprovalSheetState extends State<_ApprovalSheet> {
  bool _remember = false;

  @override
  Widget build(BuildContext context) {
    final r = widget.req;
    final high = r.risk == 'high';
    final scheme = Theme.of(context).colorScheme;
    final detail = r.name == 'run_shell'
        ? (r.args['command'] as String? ?? '')
        : const JsonEncoder.withIndent('  ').convert(r.args);
    // Tools that explain themselves (e.g. "Let DeskPilot control Spotify for this task") get a plain title.
    final explained = r.reason.isNotEmpty && !r.reason.startsWith('Agent wants to run');
    final isUi = r.name.startsWith('ui_');

    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Icon(high ? Icons.warning_amber : Icons.help_outline, color: high ? scheme.error : scheme.primary),
            const SizedBox(width: 8),
            Expanded(
              child: Text(explained ? r.reason : 'Allow ${r.name}?', style: Theme.of(context).textTheme.titleLarge),
            ),
          ]),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(color: scheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(8)),
            child: SelectableText(detail, style: const TextStyle(fontFamily: 'monospace')),
          ),
          if (isUi && !high)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text(
                  'Covers clicks and typing in this app until this request is done. '
                  'Send, delete or pay buttons will still ask.',
                  style: Theme.of(context).textTheme.bodySmall),
            ),
          if (!high && !isUi)
            CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              value: _remember,
              onChanged: (v) => setState(() => _remember = v ?? false),
              title: Text('Always allow ${r.name} this session'),
            ),
          const SizedBox(height: 12),
          Row(children: [
            Expanded(
                child:
                    OutlinedButton(onPressed: () => Navigator.pop(context, (false, false)), child: const Text('Deny'))),
            const SizedBox(width: 12),
            Expanded(
                child: FilledButton(
                    onPressed: () => Navigator.pop(context, (true, _remember)), child: const Text('Approve'))),
          ]),
        ]),
      ),
    );
  }
}

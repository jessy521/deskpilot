import 'dart:convert';

import 'package:flutter/material.dart';

import '../../models/models.dart';

/// Returns (approved, remember) or null if dismissed (treated as deny).
Future<(bool, bool)?> showApprovalSheet(BuildContext context, ApprovalRequest req) {
  // Close the keyboard first: the message box behind the card keeps it open otherwise, and with the card on
  // top there's nothing left to tap to hide it (an iPhone keyboard has no hide key).
  FocusManager.instance.primaryFocus?.unfocus();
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
    final detail = approvalDetail(r.name, r.args);
    // Tools that explain themselves (e.g. "Let Lapwing control Spotify for this task") get a plain title.
    final explained = r.reason.isNotEmpty && !r.reason.startsWith('Agent wants to run');
    final isUi = r.name.startsWith('ui_');

    return SafeArea(
      // scrolls when it doesn't fit (landscape, long code), so Approve and Deny are always reachable
      child: SingleChildScrollView(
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
            constraints: BoxConstraints(maxHeight: MediaQuery.of(context).size.height * 0.4),
            decoration: BoxDecoration(color: scheme.surfaceContainerHighest, borderRadius: BorderRadius.circular(8)),
            // long code scrolls inside the card instead of pushing the buttons off screen
            child:
                SingleChildScrollView(child: SelectableText(detail, style: const TextStyle(fontFamily: 'monospace'))),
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

/// What an approval card shows: short details as "key: value" lines, then the main text (code, a command,
/// file contents) as it really looks, with its line breaks, instead of JSON with \n escapes.
String approvalDetail(String tool, Map<String, dynamic> args) {
  const main = ['command', 'text', 'type_text', 'content', 'script', 'code'];
  const hidden = {'id', 'replace', 'overwrite', 'submit'}; // internal ids and flags mean nothing to the user
  final body = main.map((k) => args[k]).whereType<String>().firstOrNull;
  final lines = <String>[
    for (final e in args.entries)
      if (!main.contains(e.key) && !hidden.contains(e.key) && e.value != null && '${e.value}'.isNotEmpty)
        '${e.key}: ${e.value is String ? e.value : const JsonEncoder().convert(e.value)}',
  ];
  if (body == null) return lines.isEmpty ? const JsonEncoder.withIndent('  ').convert(args) : lines.join('\n');
  return lines.isEmpty ? body : '${lines.join('\n')}\n\n$body';
}

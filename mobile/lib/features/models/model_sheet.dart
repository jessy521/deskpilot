import 'package:flutter/material.dart';

import '../../models/models_state.dart';
import '../chat/session_controller.dart';

/// Pick the laptop's main AI model. Models without a key are listed too, greyed out, with where to add one:
/// keys never travel from the phone.
Future<void> showModelSheet(BuildContext context, SessionController s) => showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      showDragHandle: true,
      builder: (c) => ListenableBuilder(
        listenable: s,
        builder: (c, _) => _ModelSheet(s.models, onPick: (m) {
          s.setModel(m);
          Navigator.pop(c);
        }),
      ),
    );

class _ModelSheet extends StatelessWidget {
  final ModelsState m;
  final void Function(String model) onPick;
  const _ModelSheet(this.m, {required this.onPick});

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final missing = m.options.where((o) => !o.ready).toList();
    final ready = m.options.where((o) => o.ready).toList();
    return SafeArea(
      child: ConstrainedBox(
        constraints: BoxConstraints(maxHeight: MediaQuery.of(context).size.height * 0.8),
        child: ListView(shrinkWrap: true, padding: const EdgeInsets.only(bottom: 16), children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
            child: Text('AI model on the laptop', style: t.titleLarge),
          ),
          if (!m.known)
            const ListTile(
                leading: Icon(Icons.update),
                title: Text('Update Lapwing on the laptop to choose the model from here'))
          else ...[
            if (!m.cloud)
              ListTile(
                  leading: const Icon(Icons.key_off),
                  title: const Text('No AI model is set up yet'),
                  subtitle: Text(m.hint)),
            for (final o in ready)
              ListTile(
                leading: Icon(o.model == m.mainModel ? Icons.radio_button_checked : Icons.radio_button_unchecked),
                title: Text(o.label),
                subtitle: Text([if (!o.vision) 'Can\'t see the screen', if (o.note.isNotEmpty) o.note].join(' · ')),
                onTap: o.model == m.mainModel ? null : () => onPick(o.model),
              ),
            if (missing.isNotEmpty) ...[
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 4),
                child: Text('Need a key on the laptop', style: t.labelLarge),
              ),
              for (final o in missing)
                ListTile(enabled: false, title: Text(o.label), subtitle: Text(o.note)),
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
                child: Text('Add keys on the laptop: menu bar icon → Open Lapwing panel… → Models and keys.',
                    style: t.bodySmall),
              ),
            ],
          ],
        ]),
      ),
    );
  }
}

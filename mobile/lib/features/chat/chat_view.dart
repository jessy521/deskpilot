import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../models/models.dart';
import 'session_controller.dart';

class ChatView extends StatefulWidget {
  const ChatView({super.key});

  @override
  State<ChatView> createState() => _ChatViewState();
}

class _ChatViewState extends State<ChatView> {
  final _input = TextEditingController();
  final _scroll = ScrollController();

  void _send(SessionController s) {
    s.sendText(_input.text);
    _input.clear();
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<SessionController>();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
    });

    return Column(children: [
      Expanded(
        child: ListView.builder(
          controller: _scroll,
          padding: const EdgeInsets.all(12),
          itemCount: s.timeline.length,
          itemBuilder: (_, i) => switch (s.timeline[i]) {
            // reply buttons only on the latest message, so old choices can't be re-sent by accident
            ChatMessage m => _Bubble(m, actionable: i == s.timeline.length - 1 && !s.busy),
            ToolEvent t => _ToolChip(t),
            _ => const SizedBox.shrink(),
          },
        ),
      ),
      SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 4, 12, 8),
          child: Row(children: [
            Expanded(
              child: TextField(
                controller: _input,
                enabled: s.connected && s.deviceOnline,
                minLines: 1,
                maxLines: 4,
                textInputAction: TextInputAction.send,
                onSubmitted: (_) => _send(s),
                decoration: const InputDecoration(
                  hintText: 'Ask your laptop to do something…',
                  border: OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(24))),
                  contentPadding: EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                ),
              ),
            ),
            const SizedBox(width: 8),
            IconButton.filled(
              icon: const Icon(Icons.send),
              onPressed: s.busy || !s.connected ? null : () => _send(s),
            ),
          ]),
        ),
      ),
    ]);
  }
}

class _Bubble extends StatelessWidget {
  final ChatMessage m;
  final bool actionable;
  const _Bubble(this.m, {this.actionable = false});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final isUser = m.sender == Sender.user;
    final color = switch (m.sender) {
      Sender.user => scheme.primaryContainer,
      Sender.agent => scheme.surfaceContainerHighest,
      Sender.system => scheme.errorContainer,
    };
    final s = context.read<SessionController>();
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 4),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.8),
      decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(16)),
      child: SelectableText(m.text),
    );
    final extras = <Widget>[
      if (m.handover != null)
        FilledButton.icon(
          onPressed: s.onTakeControl,
          icon: const Icon(Icons.touch_app),
          label: const Text('Take control'),
        ),
      if (actionable)
        for (final o in m.options) ActionChip(label: Text(o), onPressed: () => s.sendText(o)),
    ];
    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Column(
        crossAxisAlignment: isUser ? CrossAxisAlignment.end : CrossAxisAlignment.start,
        children: [
          if (m.text.isNotEmpty) bubble,
          if (extras.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Wrap(spacing: 8, runSpacing: 4, children: extras),
            ),
        ],
      ),
    );
  }
}

class _ToolChip extends StatelessWidget {
  final ToolEvent t;
  const _ToolChip(this.t);

  @override
  Widget build(BuildContext context) {
    final icon = switch (t.ok) {
      null => const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2)),
      true => const Icon(Icons.check_circle, size: 16, color: Colors.green),
      false => const Icon(Icons.cancel, size: 16, color: Colors.redAccent),
    };
    final label = t.name == 'run_shell' ? '\$ ${t.args['command']}' : t.name;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(children: [
        icon,
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            t.summary.isEmpty ? label : '$label · ${t.summary}',
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: Theme.of(context).textTheme.bodySmall?.copyWith(fontFamily: 'monospace'),
          ),
        ),
      ]),
    );
  }
}

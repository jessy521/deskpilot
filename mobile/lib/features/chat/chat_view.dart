import 'package:flutter/material.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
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
      Sender.info => Colors.transparent,
    };
    if (m.sender == Sender.info) {
      // neutral note, centered, no bubble
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Center(
          child: Text(m.text,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
        ),
      );
    }
    final s = context.read<SessionController>();
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 4),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.8),
      decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(16)),
      // the agent writes Markdown (bold, lists, code); render it instead of showing raw ** and *
      child: m.sender == Sender.agent ? _AgentText(m.text) : SelectableText(m.text),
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
    final label = toolLabel(t);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(children: [
        icon,
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            // details only matter when something went wrong
            t.ok == false && t.summary.isNotEmpty ? '$label · ${t.summary}' : label,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: t.name == 'run_shell'
                ? Theme.of(context).textTheme.bodySmall?.copyWith(fontFamily: 'monospace')
                : Theme.of(context).textTheme.bodySmall,
          ),
        ),
      ]),
    );
  }
}

/// Plain-language line for a tool step ("Read Notes window", "Pressed "Play"", "Notes · script").
String toolLabel(ToolEvent t) {
  final a = t.args;
  String s(String k) => (a[k] ?? '').toString();
  String host(String url) => Uri.tryParse(url)?.host.replaceFirst('www.', '') ?? url;
  String quoted(String text) => '“${text.length > 40 ? '${text.substring(0, 39)}…' : text}”';
  switch (t.name) {
    case 'run_shell':
      return '\$ ${s('command')}';
    case 'open_app':
      return 'Open ${s('name')}';
    case 'open_url':
      return s('browser').isEmpty ? 'Open ${host(s('url'))}' : 'Open ${host(s('url'))} in ${s('browser')}';
    case 'find_app':
      return 'Look for ${quoted(s('query'))}';
    case 'app_control':
      final action = s('action');
      return action == 'list' ? 'Check running apps' : '${action[0].toUpperCase()}${action.substring(1)} ${s('name')}';
    case 'media':
      final app = s('app').isEmpty ? 'Spotify' : s('app');
      return switch (s('action')) {
        'search' => '$app · search ${quoted(s('query'))}',
        'now_playing' => '$app · check what\'s playing',
        'set_volume' => 'Volume ${s('volume')}',
        'play_uri' => '$app · play link',
        final x => '$app · $x',
      };
    case 'run_applescript':
      final m = RegExp(r'tell application (?:id )?"([^"]+)"').firstMatch(s('script'));
      return m == null ? 'AppleScript' : '${m.group(1)} · script';
    case 'open_in_terminal':
      return 'Terminal: ${s('command')}';
    case 'ui_snapshot':
      return s('app').isEmpty ? 'Read the front window' : 'Read ${s('app')} window';
    case 'ui_press':
      final m = RegExp(r'press "(.*)"').firstMatch(t.summary);
      return m == null ? 'Press a button' : 'Pressed ${quoted(m.group(1)!)}';
    case 'ui_type':
      return 'Type ${quoted(s('text'))}${a['submit'] == true ? ' ⏎' : ''}';
    case 'ui_key':
      final mods = (a['mods'] as List?)
              ?.map((m) => switch (m) {
                    'cmd' => '⌘',
                    'shift' => '⇧',
                    'alt' => '⌥',
                    'ctrl' => '⌃',
                    _ => '',
                  })
              .join() ??
          '';
      return 'Press $mods${s('key')}';
    case 'list_dir':
      return 'List ${s('path')}';
    case 'read_file':
      return 'Read ${s('path')}';
    case 'write_file':
      return 'Write ${s('path')}';
    case 'screenshot':
      return 'Screenshot';
    default:
      return t.name;
  }
}

/// Markdown for agent replies, styled to sit inside a chat bubble. Links aren't followed: text from
/// the laptop is untrusted, so we don't open URLs from it with a tap.
class _AgentText extends StatelessWidget {
  final String text;
  const _AgentText(this.text);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final base = theme.textTheme.bodyMedium!;
    return MarkdownBody(
      data: text,
      selectable: true,
      softLineBreak: true,
      styleSheet: MarkdownStyleSheet.fromTheme(theme).copyWith(
        p: base,
        listBullet: base,
        listIndent: 18,
        blockSpacing: 8,
        h1: theme.textTheme.titleMedium,
        h2: theme.textTheme.titleMedium,
        h3: theme.textTheme.titleSmall,
        code: base.copyWith(
            fontFamily: 'monospace',
            fontSize: base.fontSize! * 0.9,
            backgroundColor: theme.colorScheme.surfaceContainerHigh),
        codeblockDecoration: BoxDecoration(
          color: theme.colorScheme.surfaceContainerHigh,
          borderRadius: BorderRadius.circular(8),
        ),
      ),
    );
  }
}

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../core/api_client.dart';
import '../../core/config.dart';

/// Shows a 6-digit code + the command to run on the laptop. (Phase 3: QR code.)
class PairSheet extends StatefulWidget {
  const PairSheet({super.key});

  @override
  State<PairSheet> createState() => _PairSheetState();
}

class _PairSheetState extends State<PairSheet> {
  late final Future<String> _code = context.read<ApiClient>().startPairing();

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(24),
      child: FutureBuilder<String>(
        future: _code,
        builder: (context, snap) {
          if (!snap.hasData) {
            return SizedBox(height: 160, child: Center(child: snap.hasError ? Text('${snap.error}') : const CircularProgressIndicator()));
          }
          final code = snap.data!;
          final cmd = 'deskpilot pair --server ${AppConfig.apiBase} --code $code';
          return Column(mainAxisSize: MainAxisSize.min, children: [
            Text('Pair a laptop', style: Theme.of(context).textTheme.titleLarge),
            const SizedBox(height: 16),
            Text(code, style: Theme.of(context).textTheme.displayMedium?.copyWith(letterSpacing: 8)),
            const SizedBox(height: 8),
            const Text('Valid for 5 minutes. On your laptop run:'),
            const SizedBox(height: 8),
            ListTile(
              tileColor: Theme.of(context).colorScheme.surfaceContainerHighest,
              title: Text(cmd, style: const TextStyle(fontFamily: 'monospace', fontSize: 12)),
              trailing: IconButton(
                icon: const Icon(Icons.copy),
                onPressed: () => Clipboard.setData(ClipboardData(text: cmd)),
              ),
            ),
            const SizedBox(height: 16),
            FilledButton(onPressed: () => Navigator.pop(context), child: const Text('Done')),
          ]);
        },
      ),
    );
  }
}

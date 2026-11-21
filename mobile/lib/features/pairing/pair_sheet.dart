import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:provider/provider.dart';

import '../../core/api_client.dart';
import '../../core/e2ee.dart';
import '../../core/pairing.dart';

/// Pair a laptop: scan the QR code it shows (or paste its pairing link). Returns the laptop's name.
class PairScreen extends StatefulWidget {
  const PairScreen({super.key});

  @override
  State<PairScreen> createState() => _PairScreenState();
}

class _PairScreenState extends State<PairScreen> {
  final _scanner = MobileScannerController(formats: const [BarcodeFormat.qrCode]);
  final _paste = TextEditingController();
  bool _busy = false;
  bool _manual = false;
  String? _error;

  @override
  void dispose() {
    _scanner.dispose();
    _paste.dispose();
    super.dispose();
  }

  Future<void> _use(String raw) async {
    if (_busy) return;
    final link = PairingLink.parse(raw);
    if (link == null) {
      setState(() => _error = "That isn't a DeskPilot pairing code.");
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = context.read<ApiClient>();
    await _scanner.stop();
    try {
      await pairWithLink(api, link);
      HapticFeedback.mediumImpact();
      if (mounted) Navigator.of(context).pop(link.laptopName);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _error = e.toString().replaceFirst('Exception: ', '');
      });
      if (!_manual) await _scanner.start();
    }
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Pair a laptop')),
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.all(20), children: [
          Text(
              'On your laptop, open DeskPilot and choose Pair a phone (or run `deskpilot pair`). '
              'Then scan the QR code it shows.',
              style: text.bodyMedium),
          const SizedBox(height: 16),
          if (!_manual)
            AspectRatio(
              aspectRatio: 1,
              child: ClipRRect(
                borderRadius: BorderRadius.circular(16),
                child: Stack(fit: StackFit.expand, children: [
                  MobileScanner(
                    controller: _scanner,
                    onDetect: (cap) {
                      final v = cap.barcodes.map((b) => b.rawValue).whereType<String>().firstOrNull;
                      if (v != null) _use(v);
                    },
                    errorBuilder: (context, err) => Center(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Text('Camera unavailable (${err.errorCode.name}). Paste the link instead.',
                            textAlign: TextAlign.center),
                      ),
                    ),
                  ),
                  if (_busy) const ColoredBox(color: Colors.black54, child: Center(child: CircularProgressIndicator())),
                ]),
              ),
            )
          else ...[
            TextField(
              controller: _paste,
              minLines: 2,
              maxLines: 4,
              decoration: InputDecoration(
                labelText: 'Pairing link (deskpilot://pair?…)',
                border: const OutlineInputBorder(),
                suffixIcon: IconButton(
                  tooltip: 'Paste',
                  icon: const Icon(Icons.content_paste),
                  onPressed: () async => _paste.text = (await Clipboard.getData('text/plain'))?.text ?? '',
                ),
              ),
            ),
            const SizedBox(height: 12),
            FilledButton(onPressed: _busy ? null : () => _use(_paste.text), child: Text(_busy ? 'Pairing…' : 'Pair')),
          ],
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ),
          const SizedBox(height: 8),
          TextButton(
            onPressed: _busy
                ? null
                : () async {
                    setState(() => _manual = !_manual);
                    _manual ? await _scanner.stop() : await _scanner.start();
                  },
            child: Text(_manual ? 'Scan the QR code instead' : 'No camera? Paste the link instead'),
          ),
          const SizedBox(height: 8),
          Row(children: [
            const Icon(Icons.lock, size: 16),
            const SizedBox(width: 6),
            Expanded(
                child: Text(
                    'The code carries a secret only your phone and laptop see, so the connection is '
                    'end-to-end encrypted from the first message.',
                    style: text.bodySmall)),
          ]),
        ]),
      ),
    );
  }
}

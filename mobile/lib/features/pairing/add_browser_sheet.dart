import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';
import 'package:provider/provider.dart';

import '../../core/add_browser.dart';
import '../../core/api_client.dart';
import '../../core/e2ee.dart';
import '../../models/models.dart';

/// Add a browser: scan the code a browser shows (Lapwing in a browser → Pair with a computer → Use my phone),
/// choose the laptops it may reach, and ask each one to add it with this phone's access.
class AddBrowserScreen extends StatefulWidget {
  const AddBrowserScreen({super.key});

  @override
  State<AddBrowserScreen> createState() => _AddBrowserScreenState();
}

class _AddBrowserScreenState extends State<AddBrowserScreen> {
  final _scanner = MobileScannerController(formats: const [BarcodeFormat.qrCode]);
  BrowserCode? _code;
  String? _error;
  List<Device>? _laptops; // paired with this phone
  final Set<String> _chosen = {};
  final Map<String, String> _results = {}; // laptop id → what happened
  bool _sending = false;

  @override
  void dispose() {
    _scanner.dispose();
    super.dispose();
  }

  Future<void> _scanned(String raw) async {
    if (_code != null) return;
    final code = BrowserCode.parse(raw);
    if (code == null) {
      setState(() => _error = raw.startsWith('lapwing://pair')
          ? 'That\'s a laptop\'s pairing code. Use Pair laptop for that.'
          : 'That isn\'t a Lapwing browser code. In the browser choose Pair with a computer → Use my phone.');
      return;
    }
    if (!code.sameServer()) {
      setState(() => _error = 'That browser uses a different Lapwing server (${code.server}).');
      return;
    }
    HapticFeedback.mediumImpact();
    await _scanner.stop();
    setState(() {
      _code = code;
      _error = null;
    });
    await _loadLaptops();
  }

  Future<void> _loadLaptops() async {
    final api = context.read<ApiClient>();
    try {
      final all = await api.devices();
      final mine = <Device>[];
      for (final d in all) {
        if (await LaptopKeyStore.load(d.id) != null) mine.add(d);
      }
      if (!mounted) return;
      setState(() {
        _laptops = mine;
        _chosen
          ..clear()
          ..addAll(mine.where((d) => d.online).map((d) => d.id));
      });
    } catch (e) {
      if (mounted) setState(() => _error = 'Couldn\'t load your laptops: $e');
    }
  }

  Future<void> _add() async {
    final code = _code, laptops = _laptops;
    if (code == null || laptops == null || _chosen.isEmpty) return;
    final token = context.read<ApiClient>().token;
    if (token == null) return;
    setState(() {
      _sending = true;
      _results.clear();
    });
    await Future.wait(laptops.where((d) => _chosen.contains(d.id)).map((d) async {
      final r = await addBrowserTo(d.id, token, code);
      if (mounted) setState(() => _results[d.id] = r.describe(d.name));
    }));
    if (mounted) setState(() => _sending = false);
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    final code = _code;
    return Scaffold(
      appBar: AppBar(title: const Text('Add a browser')),
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.all(20), children: [
          if (code == null) ...[
            Text('In Lapwing in a browser, choose Pair with a computer → Use my phone. Then scan the code it shows.',
                style: text.bodyMedium),
            const SizedBox(height: 16),
            AspectRatio(
              aspectRatio: 1,
              child: ClipRRect(
                borderRadius: BorderRadius.circular(16),
                child: MobileScanner(
                  controller: _scanner,
                  onDetect: (cap) {
                    final v = cap.barcodes.map((b) => b.rawValue).whereType<String>().firstOrNull;
                    if (v != null) _scanned(v);
                  },
                  errorBuilder: (context, err) => Center(
                    child: Padding(
                      padding: const EdgeInsets.all(16),
                      child: Text('Camera unavailable (${err.errorCode.name}).', textAlign: TextAlign.center),
                    ),
                  ),
                ),
              ),
            ),
          ] else ...[
            ListTile(
              contentPadding: EdgeInsets.zero,
              leading: const Icon(Icons.web),
              title: Text(code.name),
              subtitle: const Text('Gets the same access as this phone. Giving it more is done at the laptop.'),
            ),
            const SizedBox(height: 8),
            Text('Which laptops may it reach?', style: text.titleSmall),
            if (_laptops == null)
              const Padding(padding: EdgeInsets.all(24), child: Center(child: CircularProgressIndicator()))
            else if (_laptops!.isEmpty)
              const Padding(padding: EdgeInsets.symmetric(vertical: 12), child: Text('This phone isn\'t paired with any laptop yet.'))
            else
              for (final d in _laptops!)
                CheckboxListTile(
                  contentPadding: EdgeInsets.zero,
                  value: _chosen.contains(d.id),
                  onChanged: _sending || !d.online
                      ? null
                      : (v) => setState(() => v == true ? _chosen.add(d.id) : _chosen.remove(d.id)),
                  title: Text(d.name),
                  subtitle: Text(_results[d.id] ?? (d.online ? 'Online' : 'Offline: it can be added when it\'s on')),
                ),
            const SizedBox(height: 12),
            if (_results.isEmpty || _sending)
              FilledButton(
                onPressed: _sending || _chosen.isEmpty ? null : _add,
                child: Text(_sending ? 'Adding…' : 'Add'),
              )
            else
              FilledButton(onPressed: () => Navigator.of(context).pop(), child: const Text('Done')),
          ],
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ),
          const SizedBox(height: 12),
          Row(children: [
            const Icon(Icons.lock, size: 16),
            const SizedBox(width: 6),
            Expanded(
                child: Text(
                    'The code carries a secret that goes from this phone to your laptops end-to-end encrypted. '
                    'The server can\'t read it, so it can\'t pose as either side.',
                    style: text.bodySmall)),
          ]),
        ]),
      ),
    );
  }
}

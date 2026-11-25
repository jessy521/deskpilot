import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import '../../core/e2ee.dart';

/// Scan a Windows PC's unlock code (Lapwing tray menu → Allow unlocking from my phone), so this phone can
/// type on that PC's lock screen. Pops `true` once the code is saved.
class UnlockScanScreen extends StatefulWidget {
  final String deviceId;
  final String pcName;
  const UnlockScanScreen({super.key, required this.deviceId, required this.pcName});

  @override
  State<UnlockScanScreen> createState() => _UnlockScanScreenState();
}

class _UnlockScanScreenState extends State<UnlockScanScreen> {
  final _scanner = MobileScannerController(formats: const [BarcodeFormat.qrCode]);
  bool _done = false;
  String? _error;

  @override
  void dispose() {
    _scanner.dispose();
    super.dispose();
  }

  Future<void> _use(String raw) async {
    if (_done) return;
    final link = UnlockLink.parse(raw);
    if (link == null) {
      setState(() => _error = "That isn't a Lapwing unlock code. On the PC, open the Lapwing tray menu and "
          'choose Allow unlocking from my phone.');
      return;
    }
    if (link.deviceId != widget.deviceId) {
      setState(() => _error = 'That code is for a different PC. Scan the code shown on ${widget.pcName}.');
      return;
    }
    _done = true;
    await _scanner.stop();
    await UnlockKeyStore.save(link);
    HapticFeedback.mediumImpact();
    if (mounted) Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    final text = Theme.of(context).textTheme;
    return Scaffold(
      appBar: AppBar(title: const Text('Unlock from phone')),
      body: SafeArea(
        child: ListView(padding: const EdgeInsets.all(20), children: [
          Text(
              'On ${widget.pcName}, open the Lapwing icon by the clock and choose Allow unlocking from my phone. '
              'Windows asks an administrator to confirm, then shows a code: scan it here.',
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
                  if (v != null) _use(v);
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
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(top: 12),
              child: Text(_error!, style: TextStyle(color: Theme.of(context).colorScheme.error)),
            ),
          const SizedBox(height: 16),
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Icon(Icons.lock, size: 16),
            const SizedBox(width: 6),
            Expanded(
                child: Text(
                    "Then, when the PC is locked, Take control types on its lock screen and you enter your PIN "
                    "yourself. Only this phone can do that: what you type is sealed with a key only the PC's "
                    'unlock service has, and Lapwing never stores your PIN.',
                    style: text.bodySmall)),
          ]),
        ]),
      ),
    );
  }
}

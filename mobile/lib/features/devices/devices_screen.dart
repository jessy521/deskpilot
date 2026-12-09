import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/api_client.dart';
import '../../core/e2ee.dart';
import '../../models/models.dart';
import '../chat/session_screen.dart';
import '../pairing/add_browser_sheet.dart';
import '../pairing/pair_sheet.dart';

class DevicesScreen extends StatefulWidget {
  const DevicesScreen({super.key});

  @override
  State<DevicesScreen> createState() => _DevicesScreenState();
}

class _DevicesScreenState extends State<DevicesScreen> {
  late Future<List<Device>> _future;
  Set<String> _paired = {}; // laptops this phone holds a pair key for

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  Future<List<Device>> _load() async {
    final devices = await context.read<ApiClient>().devices();
    final paired = <String>{};
    for (final d in devices) {
      if (await LaptopKeyStore.load(d.id) != null) paired.add(d.id);
    }
    _paired = paired;
    return devices;
  }

  // Block body: an arrow would return the Future from setState's callback, which Flutter rejects.
  void _reload() {
    final f = _load();
    setState(() {
      _future = f;
    });
  }

  /// A laptop on this account that this phone can't talk to (disconnected on the laptop, or paired from
  /// another phone): explain, and offer to scan its code.
  Future<void> _notPaired(Device d) async {
    final scan = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        icon: const Icon(Icons.link_off),
        title: Text('${d.name} isn\'t paired'),
        content: const Text('This phone isn\'t paired with this laptop. On the laptop, open the Lapwing '
            'menu and choose Pair a phone, then scan the code it shows.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Not now')),
          FilledButton.icon(
              onPressed: () => Navigator.pop(c, true),
              icon: const Icon(Icons.qr_code_scanner),
              label: const Text('Scan code')),
        ],
      ),
    );
    if (scan == true) await _pair();
  }

  void _toast(String msg) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 3)));

  Future<void> _pair() async {
    final name = await Navigator.of(context).push<String>(MaterialPageRoute(builder: (_) => const PairScreen()));
    if (name != null) {
      _toast('🔒 Paired with $name, end-to-end encrypted.');
      _reload();
    }
  }

  Future<void> _rename(Device d) async {
    final ctl = TextEditingController(text: d.name);
    final name = await showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Rename laptop'),
        content: TextField(
          controller: ctl,
          autofocus: true,
          maxLength: 60,
          textCapitalization: TextCapitalization.words,
          onSubmitted: (v) => Navigator.pop(c, v),
          decoration: const InputDecoration(border: OutlineInputBorder()),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, ctl.text), child: const Text('Save')),
        ],
      ),
    );
    if (name == null || name.trim().isEmpty || name.trim() == d.name || !mounted) return;
    try {
      await context.read<ApiClient>().renameDevice(d.id, name.trim());
      _reload();
    } catch (e) {
      _toast('$e');
    }
  }

  Future<void> _remove(Device d) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (c) => AlertDialog(
        title: Text('Remove ${d.name}?'),
        content: const Text('It will need to be paired again (scan its QR code) to use it from this account.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Remove')),
        ],
      ),
    );
    if (ok != true || !mounted) return;
    await context.read<ApiClient>().revokeDevice(d.id);
    await LaptopKeyStore.forget(d.id);
    _reload();
  }

  void _laptopMenu(Device d) => showModalBottomSheet(
        context: context,
        builder: (c) => SafeArea(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            ListTile(
              leading: const Icon(Icons.edit),
              title: const Text('Rename'),
              onTap: () {
                Navigator.pop(c);
                _rename(d);
              },
            ),
            ListTile(
              leading: const Icon(Icons.delete),
              title: const Text('Remove'),
              onTap: () {
                Navigator.pop(c);
                _remove(d);
              },
            ),
          ]),
        ),
      );

  Future<void> _deleteAccount() async {
    final pw = TextEditingController();
    final password = await showDialog<String>(
      context: context,
      builder: (c) => AlertDialog(
        title: const Text('Delete account?'),
        content: Column(mainAxisSize: MainAxisSize.min, children: [
          const Text('This deletes your account and unpairs every laptop on it. It cannot be undone.'),
          const SizedBox(height: 12),
          TextField(
            controller: pw,
            obscureText: true,
            decoration: const InputDecoration(labelText: 'Password', border: OutlineInputBorder()),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: Theme.of(c).colorScheme.error),
            onPressed: () => Navigator.pop(c, pw.text),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (password == null || password.isEmpty || !mounted) return;
    try {
      await context.read<ApiClient>().deleteAccount(password);
    } catch (e) {
      _toast('$e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = context.watch<ApiClient>();
    return Scaffold(
      appBar: AppBar(title: const Text('Your laptops'), actions: [
        IconButton(icon: const Icon(Icons.refresh), onPressed: _reload),
        PopupMenuButton<String>(
          icon: const Icon(Icons.more_vert),
          onSelected: (v) {
            if (v == 'browser') {
              Navigator.of(context).push(MaterialPageRoute(builder: (_) => const AddBrowserScreen()));
            }
            if (v == 'logout') api.logout();
            if (v == 'delete') _deleteAccount();
          },
          itemBuilder: (_) => [
            PopupMenuItem(enabled: false, child: Text(api.email ?? 'Signed in')),
            const PopupMenuItem(
                value: 'browser',
                child: ListTile(contentPadding: EdgeInsets.zero, leading: Icon(Icons.web), title: Text('Add a browser'))),
            const PopupMenuItem(value: 'logout', child: Text('Sign out')),
            const PopupMenuItem(value: 'delete', child: Text('Delete account…')),
          ],
        ),
      ]),
      floatingActionButton: FloatingActionButton.extended(
        icon: const Icon(Icons.qr_code_scanner),
        label: const Text('Pair laptop'),
        onPressed: _pair,
      ),
      body: FutureBuilder<List<Device>>(
        future: _future,
        builder: (context, snap) {
          if (snap.connectionState != ConnectionState.done) {
            return const Center(child: CircularProgressIndicator());
          }
          if (snap.hasError) return Center(child: Text('${snap.error}'));
          final devices = snap.data!;
          if (devices.isEmpty) {
            return const Center(
              child: Padding(
                padding: EdgeInsets.all(32),
                child: Text(
                    'No laptops yet.\n\nInstall Lapwing on your laptop, choose Pair a phone, '
                    'then tap "Pair laptop" here and scan the code.',
                    textAlign: TextAlign.center),
              ),
            );
          }
          return RefreshIndicator(
            onRefresh: () async => _reload(),
            child: ListView(
              children: [
                for (final d in devices)
                  if (!_paired.contains(d.id))
                    ListTile(
                      leading: const Icon(Icons.laptop_mac),
                      title: Text(d.name),
                      subtitle: Text('Not paired · pair from the laptop',
                          style: TextStyle(color: Theme.of(context).colorScheme.error)),
                      trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                        // Icon(Icons.link_off, size: 18, color: Theme.of(context).colorScheme.error),
                        IconButton(icon: const Icon(Icons.more_vert), onPressed: () => _laptopMenu(d)),
                      ]),
                      onTap: () => _notPaired(d),
                      onLongPress: () => _laptopMenu(d),
                    )
                  else
                    ListTile(
                      leading: const Icon(Icons.laptop_mac),
                      title: Text(d.name),
                      subtitle: Text(d.online
                          ? 'Online'
                          : d.sleep.waking(DateTime.now())
                              ? 'Waking…'
                              : d.sleep.asleep
                                  ? d.sleep.label(DateTime.now())
                                  : 'Offline'),
                      trailing: Row(mainAxisSize: MainAxisSize.min, children: [
                        if (!d.online && d.sleep.asleep)
                          const Icon(Icons.bedtime, size: 16, color: Colors.amber)
                        else
                          Icon(Icons.circle, size: 12, color: d.online ? Colors.green : Colors.grey),
                        IconButton(icon: const Icon(Icons.more_vert), onPressed: () => _laptopMenu(d)),
                      ]),
                      onTap: () async {
                        await Navigator.push(context, MaterialPageRoute(builder: (_) => SessionScreen(device: d)));
                        _reload();
                      },
                      onLongPress: () => _laptopMenu(d),
                    ),
              ],
            ),
          );
        },
      ),
    );
  }
}

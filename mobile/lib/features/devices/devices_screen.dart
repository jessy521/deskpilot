import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/api_client.dart';
import '../../models/models.dart';
import '../chat/session_screen.dart';
import '../pairing/pair_sheet.dart';

class DevicesScreen extends StatefulWidget {
  const DevicesScreen({super.key});

  @override
  State<DevicesScreen> createState() => _DevicesScreenState();
}

class _DevicesScreenState extends State<DevicesScreen> {
  late Future<List<Device>> _future;

  @override
  void initState() {
    super.initState();
    _future = context.read<ApiClient>().devices();
  }

  // Block body: an arrow would return the Future from setState's callback, which Flutter rejects.
  void _reload() {
    final f = context.read<ApiClient>().devices();
    setState(() {
      _future = f;
    });
  }

  @override
  Widget build(BuildContext context) {
    final api = context.read<ApiClient>();
    return Scaffold(
      appBar: AppBar(title: const Text('Your laptops'), actions: [
        IconButton(icon: const Icon(Icons.refresh), onPressed: _reload),
        IconButton(icon: const Icon(Icons.logout), onPressed: api.logout),
      ]),
      floatingActionButton: FloatingActionButton.extended(
        icon: const Icon(Icons.add_link),
        label: const Text('Pair laptop'),
        onPressed: () async {
          await showModalBottomSheet(context: context, builder: (_) => const PairSheet());
          _reload();
        },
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
            return const Center(child: Text('No laptops yet.\nTap "Pair laptop" to add one.', textAlign: TextAlign.center));
          }
          return RefreshIndicator(
            onRefresh: () async => _reload(),
            child: ListView(
              children: [
                for (final d in devices)
                  ListTile(
                    leading: const Icon(Icons.laptop_mac),
                    title: Text(d.name),
                    subtitle: Text(d.online ? 'Online' : 'Offline'),
                    trailing: Icon(Icons.circle, size: 12, color: d.online ? Colors.green : Colors.grey),
                    onTap: () => Navigator.push(context,
                        MaterialPageRoute(builder: (_) => SessionScreen(device: d))),
                    onLongPress: () async {
                      final ok = await showDialog<bool>(
                        context: context,
                        builder: (c) => AlertDialog(
                          title: Text('Remove ${d.name}?'),
                          content: const Text('The laptop will need to be paired again.'),
                          actions: [
                            TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
                            FilledButton(onPressed: () => Navigator.pop(c, true), child: const Text('Remove')),
                          ],
                        ),
                      );
                      if (ok == true) {
                        await api.revokeDevice(d.id);
                        _reload();
                      }
                    },
                  ),
              ],
            ),
          );
        },
      ),
    );
  }
}

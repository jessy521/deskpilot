import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'core/api_client.dart';
import 'features/auth/login_screen.dart';
import 'features/devices/devices_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final api = ApiClient();
  await api.restore();
  runApp(ChangeNotifierProvider.value(value: api, child: const LapwingApp()));
}

class LapwingApp extends StatelessWidget {
  const LapwingApp({super.key});

  @override
  Widget build(BuildContext context) {
    final loggedIn = context.watch<ApiClient>().isLoggedIn;
    return MaterialApp(
      title: 'Lapwing',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(colorSchemeSeed: Colors.indigo, useMaterial3: true),
      darkTheme: ThemeData(colorSchemeSeed: Colors.indigo, brightness: Brightness.dark, useMaterial3: true),
      home: loggedIn ? const DevicesScreen() : const LoginScreen(),
    );
  }
}

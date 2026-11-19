import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'core/api_client.dart';
import 'features/auth/login_screen.dart';
import 'features/devices/devices_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final api = ApiClient();
  await api.restore();
  runApp(ChangeNotifierProvider.value(value: api, child: const DeskPilotApp()));
}

class DeskPilotApp extends StatelessWidget {
  const DeskPilotApp({super.key});

  @override
  Widget build(BuildContext context) {
    final loggedIn = context.watch<ApiClient>().isLoggedIn;
    return MaterialApp(
      title: 'DeskPilot',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(colorSchemeSeed: Colors.indigo, useMaterial3: true),
      darkTheme: ThemeData(colorSchemeSeed: Colors.indigo, brightness: Brightness.dark, useMaterial3: true),
      home: loggedIn ? const DevicesScreen() : const LoginScreen(),
    );
  }
}

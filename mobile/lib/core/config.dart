/// The public server by default; for a local backend: flutter run --dart-define=API_BASE=http://<ip>:8080
class AppConfig {
  static const apiBase = String.fromEnvironment('API_BASE', defaultValue: 'https://deskpilot.duckdns.org');

  static Uri api(String path) => Uri.parse('$apiBase$path');

  static Uri ws(String path, Map<String, String> query) {
    final base = Uri.parse(apiBase);
    return base.replace(
      scheme: base.scheme == 'https' ? 'wss' : 'ws',
      path: path,
      queryParameters: query,
    );
  }
}

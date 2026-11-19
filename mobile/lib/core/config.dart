/// Pass at build time: flutter run --dart-define=API_BASE=https://deskpilot.example.com
class AppConfig {
  static const apiBase = String.fromEnvironment('API_BASE', defaultValue: 'http://localhost:8080');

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

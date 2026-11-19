import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;

import '../models/models.dart';
import 'config.dart';

class ApiException implements Exception {
  final int status;
  final String message;
  ApiException(this.status, this.message);
  @override
  String toString() => message;
}

/// REST client + auth state. Token lives in Keychain/Keystore.
class ApiClient extends ChangeNotifier {
  static const _storage = FlutterSecureStorage();
  String? _token;

  String? get token => _token;
  bool get isLoggedIn => _token != null;

  Future<void> restore() async {
    _token = await _storage.read(key: 'user_token');
    notifyListeners();
  }

  Future<void> login(String password) async {
    final j = await _post('/api/auth/login', {'password': password}, auth: false);
    _token = j['token'] as String;
    await _storage.write(key: 'user_token', value: _token);
    notifyListeners();
  }

  Future<void> logout() async {
    _token = null;
    await _storage.delete(key: 'user_token');
    notifyListeners();
  }

  Future<List<Device>> devices() async {
    final res = await http.get(AppConfig.api('/api/devices'), headers: _headers());
    final body = _check(res) as List;
    return body.map((e) => Device.fromJson(e as Map<String, dynamic>)).toList();
  }

  Future<String> startPairing() async => (await _post('/api/pairing/start', {}))['code'] as String;

  Future<void> revokeDevice(String id) async {
    _check(await http.delete(AppConfig.api('/api/devices/$id'), headers: _headers()));
  }

  /// Returns {url, token, room} for subscribing to the laptop's screen.
  Future<Map<String, dynamic>> liveKitToken(String deviceId) =>
      _post('/api/livekit/token', {'device_id': deviceId});

  // ---- helpers ----
  Map<String, String> _headers({bool auth = true}) => {
        'Content-Type': 'application/json',
        if (auth && _token != null) 'Authorization': 'Bearer $_token',
      };

  Future<Map<String, dynamic>> _post(String path, Map<String, dynamic> body, {bool auth = true}) async {
    final res = await http.post(AppConfig.api(path), headers: _headers(auth: auth), body: jsonEncode(body));
    return (_check(res) as Map).cast<String, dynamic>();
  }

  dynamic _check(http.Response res) {
    if (res.statusCode == 401) {
      logout();
    }
    if (res.statusCode >= 400) {
      String msg = 'Request failed (${res.statusCode})';
      try {
        msg = (jsonDecode(res.body) as Map)['error'] as String? ?? msg;
      } catch (_) {}
      throw ApiException(res.statusCode, msg);
    }
    return res.body.isEmpty ? {} : jsonDecode(res.body);
  }
}

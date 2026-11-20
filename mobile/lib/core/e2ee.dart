import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:cryptography/cryptography.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// End-to-end encryption with the laptop. Mirrors desktop/deskpilot_agent/e2ee.py exactly
/// (same labels, AAD and byte layout); test/e2ee_test.dart checks the shared test vectors.
const _protocol = 'deskpilot-e2ee-v1';
const maxSkewSeconds = 300;

final _aes = AesGcm.with256bits();
final _x25519 = X25519();

Future<List<int>> hkdf(List<int> secret, String info, {List<int> salt = const [], int length = 32}) async {
  final k = await Hkdf(hmac: Hmac.sha256(), outputLength: length)
      .deriveKey(secretKey: SecretKey(secret), nonce: salt, info: utf8.encode(info));
  return k.extractBytes();
}

/// nonce(12) || ciphertext || tag(16) — same layout as Python's AESGCM.
Future<Uint8List> seal(List<int> key, List<int> plaintext, List<int> aad, {List<int>? nonce}) async {
  final n = nonce ?? _aes.newNonce();
  final box = await _aes.encrypt(plaintext, secretKey: SecretKey(key), nonce: n, aad: aad);
  return Uint8List.fromList([...n, ...box.cipherText, ...box.mac.bytes]);
}

Future<List<int>> unseal(List<int> key, List<int> box, List<int> aad) {
  final sb = SecretBox(box.sublist(12, box.length - 16), nonce: box.sublist(0, 12), mac: Mac(box.sublist(box.length - 16)));
  return _aes.decrypt(sb, secretKey: SecretKey(key), aad: aad);
}

class HandshakeKeys {
  final String code;
  final List<int> wrapKey;
  final List<int> transcript;
  HandshakeKeys(this.code, this.wrapKey, this.transcript);
}

Future<HandshakeKeys> handshakeKeys(List<int> shared, String deviceId, List<int> phonePub, List<int> deskPub) async {
  final transcript = [...utf8.encode('$_protocol|$deviceId|'), ...phonePub, ...deskPub];
  final salt = (await Sha256().hash(transcript)).bytes;
  final sas = await hkdf(shared, 'sas', salt: salt, length: 4);
  final n = ((sas[0] << 24) | (sas[1] << 16) | (sas[2] << 8) | sas[3]) % 1000000;
  return HandshakeKeys(n.toString().padLeft(6, '0'), await hkdf(shared, 'wrap', salt: salt), transcript);
}

/// Phone side of the key setup: a fresh X25519 key pair per attempt.
class Handshake {
  final String deviceId;
  final SimpleKeyPair _pair;
  final List<int> phonePub;
  HandshakeKeys? keys;

  Handshake._(this.deviceId, this._pair, this.phonePub);

  static Future<Handshake> start(String deviceId, {List<int>? seed}) async {
    final pair = seed == null ? await _x25519.newKeyPair() : await _x25519.newKeyPairFromSeed(seed);
    final pub = await pair.extractPublicKey();
    return Handshake._(deviceId, pair, pub.bytes);
  }

  /// Called with the laptop's offer; returns the code both screens should show.
  Future<String> onOffer(List<int> deskPub) async {
    final shared = await _x25519.sharedSecretKey(
        keyPair: _pair, remotePublicKey: SimplePublicKey(deskPub, type: KeyPairType.x25519));
    keys = await handshakeKeys(await shared.extractBytes(), deviceId, phonePub, deskPub);
    return keys!.code;
  }

  /// Opens the device key the laptop sent after the user clicked Allow.
  Future<List<int>> openDeviceKey(List<int> box) => unseal(keys!.wrapKey, box, keys!.transcript);
}

class DeviceKeys {
  final String deviceId;
  final List<int> p2d, d2p, inputP2d, inputD2p;
  final String mediaKey; // hex string for LiveKit setSharedKey (it uses codeUnits)
  final _seen = <String>{};
  final _order = <String>[];

  DeviceKeys._(this.deviceId, this.p2d, this.d2p, this.inputP2d, this.inputD2p, this.mediaKey);

  static Future<DeviceKeys> derive(List<int> deviceKey, String deviceId) async {
    final media = await hkdf(deviceKey, 'media');
    return DeviceKeys._(
      deviceId,
      await hkdf(deviceKey, 'msg p2d'),
      await hkdf(deviceKey, 'msg d2p'),
      await hkdf(deviceKey, 'input p2d'),
      await hkdf(deviceKey, 'input d2p'),
      media.map((b) => b.toRadixString(16).padLeft(2, '0')).join(),
    );
  }

  List<int> _aad(String dir) => utf8.encode('$deviceId|$dir');
  List<int> _key(String dir, bool input) => dir == 'p2d' ? (input ? inputP2d : p2d) : (input ? inputD2p : d2p);

  Future<String> sealJson(Map<String, dynamic> obj, String dir, {bool input = false}) async {
    final rnd = Random.secure();
    final body = {
      ...obj,
      '_id': List.generate(16, (_) => rnd.nextInt(256).toRadixString(16).padLeft(2, '0')).join(),
      '_ts': DateTime.now().millisecondsSinceEpoch ~/ 1000,
    };
    return base64.encode(await seal(_key(dir, input), utf8.encode(jsonEncode(body)), _aad(dir)));
  }

  /// Decrypts and checks freshness and replay; throws on anything wrong.
  Future<Map<String, dynamic>> openJson(String boxB64, String dir, {bool input = false}) async {
    final Map<String, dynamic> obj;
    try {
      obj = jsonDecode(utf8.decode(await unseal(_key(dir, input), base64.decode(boxB64), _aad(dir))));
    } catch (_) {
      throw const FormatException('cannot decrypt');
    }
    final ts = (obj.remove('_ts') as num?)?.toInt() ?? 0;
    final id = obj.remove('_id') as String? ?? '';
    if ((DateTime.now().millisecondsSinceEpoch ~/ 1000 - ts).abs() > maxSkewSeconds) {
      throw const FormatException('stale message');
    }
    if (!_seen.add(id)) throw const FormatException('replayed message');
    _order.add(id);
    if (_order.length > 5000) _seen.remove(_order.removeAt(0));
    return obj;
  }
}

/// Device keys live in the iOS Keychain, one per paired laptop.
class E2eeStore {
  static const _storage = FlutterSecureStorage();
  static String _name(String deviceId) => 'e2ee:$deviceId';

  static Future<List<int>?> load(String deviceId) async {
    final v = await _storage.read(key: _name(deviceId));
    return v == null ? null : base64.decode(v);
  }

  static Future<void> save(String deviceId, List<int> key) => _storage.write(key: _name(deviceId), value: base64.encode(key));

  static Future<void> forget(String deviceId) => _storage.delete(key: _name(deviceId));
}

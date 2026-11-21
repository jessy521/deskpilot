import 'dart:convert';
import 'dart:math';
import 'dart:typed_data';

import 'package:cryptography/cryptography.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// End-to-end encryption with each paired laptop. Mirrors desktop/deskpilot_agent/e2ee.py exactly
/// (same labels, associated data and byte layout); test/e2ee_test.dart checks the shared vectors.
///
/// Pairing: the laptop's QR code carries its public key and a pairing secret that never pass through
/// the backend. This phone derives the pair key from X25519(phone, laptop) + the secret, and proves its
/// public key to the laptop with HMAC(secret, transcript). Encrypted from the very first message.
const _pairProtocol = 'deskpilot-pair-v1';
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
  final sb =
      SecretBox(box.sublist(12, box.length - 16), nonce: box.sublist(0, 12), mac: Mac(box.sublist(box.length - 16)));
  return _aes.decrypt(sb, secretKey: SecretKey(key), aad: aad);
}

String b64u(List<int> b) => base64Url.encode(b).replaceAll('=', '');
List<int> b64ud(String s) => base64Url.decode(s.padRight(s.length + (4 - s.length % 4) % 4, '='));

Future<String> phoneIdOf(List<int> pub) async => b64u((await Sha256().hash(pub)).bytes).substring(0, 16);

List<int> transcript(String offerId, List<int> laptopPub, List<int> phonePub) =>
    [...utf8.encode('$_pairProtocol|$offerId|'), ...laptopPub, ...phonePub];

Future<List<int>> claimMac(List<int> secret, String offerId, List<int> laptopPub, List<int> phonePub) async {
  final mac = await Hmac.sha256().calculateMac([...utf8.encode('claim|'), ...transcript(offerId, laptopPub, phonePub)],
      secretKey: SecretKey(secret));
  return mac.bytes;
}

Future<List<int>> pairKey(
    List<int> shared, List<int> secret, String offerId, List<int> laptopPub, List<int> phonePub) async {
  final salt = (await Sha256().hash(transcript(offerId, laptopPub, phonePub))).bytes;
  return hkdf([...shared, ...secret], 'pair key', salt: salt);
}

Future<List<int>> x25519Shared(SimpleKeyPair mine, List<int> peerPub) async {
  final s =
      await _x25519.sharedSecretKey(keyPair: mine, remotePublicKey: SimplePublicKey(peerPub, type: KeyPairType.x25519));
  return s.extractBytes();
}

/// This phone's long-term identity (one per app install), kept in the iOS Keychain / Android Keystore.
class PhoneIdentity {
  final SimpleKeyPair pair;
  final List<int> pub;
  final String id;
  PhoneIdentity._(this.pair, this.pub, this.id);

  static const _storage = FlutterSecureStorage();
  static PhoneIdentity? _cached;

  static Future<PhoneIdentity> fromSeed(List<int> seed) async {
    final pair = await _x25519.newKeyPairFromSeed(seed);
    final pub = (await pair.extractPublicKey()).bytes;
    return PhoneIdentity._(pair, pub, await phoneIdOf(pub));
  }

  static Future<PhoneIdentity> load() async {
    if (_cached != null) return _cached!;
    var seed = await _storage.read(key: 'phone_identity_v1');
    if (seed == null) {
      final rnd = Random.secure();
      seed = base64.encode(List.generate(32, (_) => rnd.nextInt(256)));
      await _storage.write(key: 'phone_identity_v1', value: seed);
    }
    return _cached = await fromSeed(base64.decode(seed));
  }
}

/// Everything derived from one laptop's pair key.
class PairKeys {
  final String deviceId, phoneId;
  final List<int> p2d, d2p, inputP2d, inputD2p;
  final _seen = <String>{};
  final _order = <String>[];

  PairKeys._(this.deviceId, this.phoneId, this.p2d, this.d2p, this.inputP2d, this.inputD2p);

  static Future<PairKeys> derive(List<int> key, String deviceId, String phoneId) async => PairKeys._(
        deviceId,
        phoneId,
        await hkdf(key, 'msg p2d'),
        await hkdf(key, 'msg d2p'),
        await hkdf(key, 'input p2d'),
        await hkdf(key, 'input d2p'),
      );

  List<int> _aad(String dir) => utf8.encode('$deviceId|$phoneId|$dir');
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

/// The pairing link a laptop shows as a QR code: deskpilot://pair?v=1&u=&o=&t=&x=&k=&n=
class PairingLink {
  final String server, offerId, claimToken, laptopName;
  final List<int> secret, laptopPub;
  PairingLink._(this.server, this.offerId, this.claimToken, this.secret, this.laptopPub, this.laptopName);

  static PairingLink? parse(String raw) {
    final uri = Uri.tryParse(raw.trim());
    if (uri == null || uri.scheme != 'deskpilot' || uri.host != 'pair') return null;
    final q = uri.queryParameters;
    try {
      final secret = b64ud(q['x'] ?? ''), pub = b64ud(q['k'] ?? '');
      if (secret.length != 16 || pub.length != 32 || (q['o'] ?? '').isEmpty || (q['t'] ?? '').isEmpty) return null;
      return PairingLink._(q['u'] ?? '', q['o']!, q['t']!, secret, pub, q['n'] ?? 'Laptop');
    } catch (_) {
      return null;
    }
  }
}

/// Pair keys per laptop, in the iOS Keychain / Android Keystore.
class LaptopKeyStore {
  static const _storage = FlutterSecureStorage();
  static String _name(String deviceId) => 'pair:$deviceId';

  static Future<List<int>?> load(String deviceId) async {
    final v = await _storage.read(key: _name(deviceId));
    return v == null ? null : base64.decode(v);
  }

  static Future<void> save(String deviceId, List<int> key) =>
      _storage.write(key: _name(deviceId), value: base64.encode(key));

  static Future<void> forget(String deviceId) => _storage.delete(key: _name(deviceId));
}

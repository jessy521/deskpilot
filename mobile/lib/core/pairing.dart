import 'dart:convert';
import 'dart:io' show Platform;

import 'package:device_info_plus/device_info_plus.dart';

import 'api_client.dart';
import 'config.dart';
import 'e2ee.dart';

/// Pairs this phone with the laptop whose QR code (pairing link) was scanned. Returns the device id.
/// The pairing secret and the laptop's key come straight from the QR, never via the backend.
Future<String> pairWithLink(ApiClient api, PairingLink link) async {
  String norm(String u) => u.replaceAll(RegExp(r'/+$'), '').toLowerCase();
  if (link.server.isNotEmpty && norm(link.server) != norm(AppConfig.apiBase)) {
    throw Exception('That laptop uses a different DeskPilot server (${link.server}).');
  }
  final me = await PhoneIdentity.load();
  final mac = await claimMac(link.secret, link.offerId, link.laptopPub, me.pub);
  final res = await api.claimPairing(link.offerId, link.claimToken,
      {'pub': base64.encode(me.pub), 'name': await phoneName(), 'mac': base64.encode(mac)});
  final deviceId = res['device_id'] as String;
  final shared = await x25519Shared(me.pair, link.laptopPub);
  await LaptopKeyStore.save(deviceId, await pairKey(shared, link.secret, link.offerId, link.laptopPub, me.pub));
  return deviceId;
}

Future<String> phoneName() async {
  try {
    final info = DeviceInfoPlugin();
    if (Platform.isIOS) return (await info.iosInfo).name;
    if (Platform.isAndroid) {
      final a = await info.androidInfo;
      return '${a.manufacturer[0].toUpperCase()}${a.manufacturer.substring(1)} ${a.model}';
    }
  } catch (_) {}
  return 'Phone';
}

import 'dart:convert';

import 'package:cryptography/cryptography.dart';
import 'package:deskpilot/core/e2ee.dart';
import 'package:flutter_test/flutter_test.dart';

/// Same vectors as desktop/tests/test_e2ee.py: if these pass on both sides, phone and laptop agree.
String hex(List<int> b) => b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();
List<int> unhex(String s) => [for (var i = 0; i < s.length; i += 2) int.parse(s.substring(i, i + 2), radix: 16)];

final phoneSeed = List.generate(32, (i) => i + 1);
final deskSeed = List.generate(32, (i) => i + 33);
final deviceKey = List.generate(32, (i) => i + 100);

void main() {
  test('handshake matches the Python vectors', () async {
    final hs = await Handshake.start('dev-1', seed: phoneSeed);
    expect(hex(hs.phonePub), '07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c');
    final desk = await X25519().newKeyPairFromSeed(deskSeed);
    final deskPub = (await desk.extractPublicKey()).bytes;
    expect(hex(deskPub), '5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b');

    expect(await hs.onOffer(deskPub), '161521');
    expect(hex(hs.keys!.wrapKey), 'cb2d26dc7f22bac90b4680e35b9a4841fb012e23568ee96d36fa3f416c9fd7ab');
    // the box the laptop produced in Python opens to the device key
    final box = unhex('00000000000000000000000095f150fb8f0a288c5583ec695c0c1955838121992776a0e1e3c7da7d'
        'ceb36f2497fc3d353de3342e3e201e84b72611fd');
    expect(await hs.openDeviceKey(box), deviceKey);
  });

  test('device key derivations and message layout match', () async {
    final dk = await DeviceKeys.derive(deviceKey, 'dev-1');
    expect(hex(dk.p2d), 'd240dd20226332d6e241ca38f672a09786ab6612361444b78ccf7952b8fcd42a');
    expect(hex(dk.d2p), 'ccdc4e1b66dbba4deb045a34873706a0487522221e97d0ac632b7bc1e98abf2f');
    expect(hex(dk.inputP2d), '5d13df4c9546f2aebf20acb2c47b9b7c0615a3eb1b589e926182be0871eeae5a');
    expect(dk.mediaKey, 'd3b6b09dc327b1ca2e1b774e483e3c8106ef157f7e4af76c2ec0c7b40ae10a76');
    final box = await seal(dk.p2d, utf8.encode('{"type":"chat.user"}'), utf8.encode('dev-1|p2d'),
        nonce: List.filled(12, 7));
    expect(hex(box), '070707070707070707070707b2896c59b2083b8f1c37bd53bdd987faf1bb160f672607e59ba1d23773239149c2d2021d');
  });

  test('round trip, replay and wrong direction are rejected', () async {
    final phone = await DeviceKeys.derive(deviceKey, 'dev-1');
    final desk = await DeviceKeys.derive(deviceKey, 'dev-1');
    final box = await phone.sealJson({'type': 'chat.user', 'payload': {'text': 'hi'}}, 'p2d');
    expect(await desk.openJson(box, 'p2d'), {'type': 'chat.user', 'payload': {'text': 'hi'}});
    expect(() => desk.openJson(box, 'p2d'), throwsFormatException);
    final other = await phone.sealJson({'type': 'x'}, 'p2d');
    expect(() => desk.openJson(other, 'd2p'), throwsFormatException);
  });
}

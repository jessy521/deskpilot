import 'dart:convert';

import 'package:cryptography/cryptography.dart';
import 'package:deskpilot/core/e2ee.dart';
import 'package:flutter_test/flutter_test.dart';

/// Same vectors as desktop/tests/test_e2ee.py: if these pass on both sides, phone and laptop agree.
String hex(List<int> b) => b.map((x) => x.toRadixString(16).padLeft(2, '0')).join();

final laptopSeed = List.generate(32, (i) => i + 1);
final phoneSeed = List.generate(32, (i) => i + 33);
final secret = List.generate(16, (i) => i + 200);

void main() {
  test('pairing matches the Python vectors', () async {
    final laptop = await X25519().newKeyPairFromSeed(laptopSeed);
    final laptopPub = (await laptop.extractPublicKey()).bytes;
    final phone = await PhoneIdentity.fromSeed(phoneSeed);
    expect(hex(laptopPub), '07a37cbc142093c8b755dc1b10e86cb426374ad16aa853ed0bdfc0b2b86d1c7c');
    expect(hex(phone.pub), '5869aff450549732cbaaed5e5df9b30a6da31cb0e5742bad5ad4a1a768f1a67b');
    expect(phone.id, 'RFcTR5RVkYIiZ1Tp');

    final shared = await x25519Shared(phone.pair, laptopPub);
    final k = await pairKey(shared, secret, 'offer-1', laptopPub, phone.pub);
    expect(hex(k), 'd05b9047fb929d09a1e68c3c45c84cd5e8f248dc8b64ca661738141247618e29');
    expect(hex(await claimMac(secret, 'offer-1', laptopPub, phone.pub)),
        '14abd6c0ad82959d1eaf829891fc004ea844b34fcac4d557b50cc71889703f14');

    final pk = await PairKeys.derive(k, 'dev-1', phone.id);
    expect(hex(pk.p2d), '8eb3397f96c729d5f8c45cec1474d890a7eecc0fe55188d0837455572504d6ee');
    expect(hex(pk.d2p), '90187b05e2a8899b9e0898e1477dbc0bde3ed30af83e811382da99288c511426');
    expect(hex(pk.inputP2d), '4379f7727302ecf94761fb0db91a0287e5aaadbcf188f1ad681013470755f4f3');
    expect(hex(pk.inputD2p), 'e386acf1e67f14e914aea11877155be1e66c0bd8a02b88bc1f34722e83a6739b');
    final box = await seal(pk.p2d, utf8.encode('{"type":"chat.user"}'), utf8.encode('dev-1|${phone.id}|p2d'),
        nonce: List.filled(12, 7));
    expect(
        hex(box), '070707070707070707070707cd103736e9494f8d5b2ac6b48085de39d2b769814ac8fc051137d50817294be98c0910d6');
  });

  test('round trip, replay and wrong direction are rejected', () async {
    final k = List.generate(32, (i) => i);
    final phone = await PairKeys.derive(k, 'dev-1', 'p1');
    final laptop = await PairKeys.derive(k, 'dev-1', 'p1');
    final box = await phone.sealJson({
      'type': 'chat.user',
      'payload': {'text': 'hi'}
    }, 'p2d');
    expect(await laptop.openJson(box, 'p2d'), {
      'type': 'chat.user',
      'payload': {'text': 'hi'}
    });
    expect(() => laptop.openJson(box, 'p2d'), throwsFormatException);
    final other = await phone.sealJson({'type': 'x'}, 'p2d');
    expect(() => laptop.openJson(other, 'd2p'), throwsFormatException);
    final otherPhone = await PairKeys.derive(k, 'dev-1', 'p2');
    final forP1 = await phone.sealJson({'type': 'x'}, 'p2d');
    expect(() => otherPhone.openJson(forP1, 'p2d'), throwsFormatException);
  });

  test('pairing links are parsed and validated', () {
    final x = b64u(secret), kk = b64u(List.filled(32, 9));
    final link =
        PairingLink.parse('lapwing://pair?v=1&u=https%3A%2F%2Fs.example&o=off&t=tok&x=$x&k=$kk&n=Jess%27s%20Mac');
    expect(link, isNotNull);
    expect(link!.server, 'https://s.example');
    expect(link.laptopName, "Jess's Mac");
    expect(link.secret, secret);
    expect(PairingLink.parse('https://evil.example/pair?o=1'), isNull);
    expect(PairingLink.parse('lapwing://pair?o=off&t=tok&x=short&k=$kk'), isNull);
  });

  test('unlock codes and keys match the PC (desktop/deskpilot_agent/unlock.py)', () async {
    final secret = List.generate(32, (i) => i);
    final link = UnlockLink.parse('lapwing-unlock:1:dev-1:AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8')!;
    expect(link.deviceId, 'dev-1');
    expect(link.secret, secret);
    expect(UnlockLink.parse('lapwing://pair?x=1'), isNull);
    expect(UnlockLink.parse('lapwing-unlock:1:dev-1:AAEC'), isNull); // too short
    final k = await UnlockKeys.derive(secret, 'dev-1');
    expect(hex(k.key), 'a4322105512b63670e10fc6293fbcd92251900fcd6ea47db3cdce58ce7cc3cef');
    // a box Python sealed with that key opens here, so the formats agree
    final py = base64.decode(
        'AAAAAAAAAAAAAAAANDeuK09gIP010sNnuBmgatdQImYKjnkJGF/Fr1kzciwPZu/5r/hFyibDQyi8jGCgxYTv2dJBjrv2gBcH5eoz5A==');
    final body = jsonDecode(utf8.decode(await unseal(k.key, py, utf8.encode('dev-1|unlock'))));
    expect(body['s'], '1234');
    // and what this phone seals opens with the same key, for this PC only
    final mine = base64.decode(await k.sealEvent({'t': 'key', 'k': 'enter'}));
    final opened = jsonDecode(utf8.decode(await unseal(k.key, mine, utf8.encode('dev-1|unlock'))));
    expect(opened['t'], 'key');
    expect(opened['_id'], isNotEmpty);
    await expectLater(unseal(k.key, mine, utf8.encode('dev-2|unlock')), throwsA(anything));
  });
}

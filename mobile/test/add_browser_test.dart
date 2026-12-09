import 'package:flutter_test/flutter_test.dart';
import 'package:deskpilot/core/add_browser.dart';
import 'package:deskpilot/core/e2ee.dart';

void main() {
  final k = b64u(List.filled(32, 2));
  final x = b64u(List.filled(16, 1));
  String link({String v = '1', String u = 'https://lapwing.club', String r = 'req-abcdefgh', String? key, String? secret}) =>
      'lapwing://add-browser?v=$v&u=${Uri.encodeComponent(u)}&r=$r&k=${key ?? k}&x=${secret ?? x}&n=Chrome%20on%20Mac';

  test('reads a browser code', () {
    final c = BrowserCode.parse(link())!;
    expect(c.request, 'req-abcdefgh');
    expect(c.name, 'Chrome on Mac');
    expect(c.pub, hasLength(32));
    expect(c.secret, hasLength(16));
    expect(c.payload['pub'], k);
    expect(c.payload['secret'], x);
  });

  test('refuses anything else', () {
    expect(BrowserCode.parse('lapwing://pair?v=1'), isNull);
    expect(BrowserCode.parse('https://lapwing.club/app/'), isNull);
    expect(BrowserCode.parse(link(v: '2')), isNull);
    expect(BrowserCode.parse(link(r: 'x')), isNull);
    expect(BrowserCode.parse(link(r: '..%2F..%2Fetc')), isNull);
    expect(BrowserCode.parse(link(key: b64u(List.filled(8, 2)))), isNull);
    expect(BrowserCode.parse(link(secret: b64u(List.filled(32, 1)))), isNull);
  });

  test('the server\'s old and new addresses are the same server', () {
    expect(BrowserCode.parse(link(u: 'https://deskpilot.duckdns.org'))!.sameServer('https://lapwing.club'), isTrue);
    expect(BrowserCode.parse(link(u: 'https://lapwing.club/'))!.sameServer('https://deskpilot.duckdns.org'), isTrue);
    expect(BrowserCode.parse(link(u: 'https://other.example'))!.sameServer('https://lapwing.club'), isFalse);
  });

  test('what the phone says about each laptop', () {
    expect(const AddResult(AddOutcome.added).describe('vivobook'), 'Added to vivobook');
    expect(const AddResult(AddOutcome.refused, 'this phone is paused here').describe('Mac'),
        'Mac refused: this phone is paused here');
  });
}

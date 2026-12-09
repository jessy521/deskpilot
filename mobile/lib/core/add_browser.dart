import 'dart:async';

import '../models/envelope.dart';
import 'config.dart';
import 'control_socket.dart';
import 'e2ee.dart';

/// "Add a browser": this phone vouches for a browser whose code it scanned
/// (docs/superpowers/specs/2026-12-09-pair-browser-with-phone-design.md).
///
/// The code: lapwing://add-browser?v=1&u=<server>&r=<mailbox>&k=<browser key>&x=<secret>&n=<name>.
/// The phone sends the key, secret and name to each chosen laptop over its own encrypted channel, so the server
/// can't swap them; each laptop adds the browser with this phone's rules and answers the browser directly.
class BrowserCode {
  final String server, request, name;
  final List<int> pub, secret;
  BrowserCode._(this.server, this.request, this.pub, this.secret, this.name);

  static final _request = RegExp(r'^[A-Za-z0-9_-]{8,64}$');

  static BrowserCode? parse(String raw) {
    final uri = Uri.tryParse(raw.trim());
    if (uri == null || uri.scheme != 'lapwing' || uri.host != 'add-browser') return null;
    final q = uri.queryParameters;
    try {
      final pub = b64ud(q['k'] ?? ''), secret = b64ud(q['x'] ?? '');
      final r = q['r'] ?? '';
      if (q['v'] != '1' || pub.length != 32 || secret.length != 16 || !_request.hasMatch(r)) return null;
      final name = (q['n'] ?? '').trim();
      return BrowserCode._(q['u'] ?? '', r, pub, secret, name.isEmpty ? 'Browser' : name);
    } catch (_) {
      return null;
    }
  }

  /// The browser is on this phone's Lapwing server (any of its addresses).
  bool sameServer([String mine = AppConfig.apiBase]) => server.isEmpty || canonicalServer(server) == canonicalServer(mine);

  Map<String, dynamic> get payload => {'request': request, 'pub': b64u(pub), 'secret': b64u(secret), 'name': name};
}

/// The one public server's old and new addresses all reach the same accounts (as in web/src/pair.ts).
const serverAliases = [
  ['https://lapwing.club', 'https://deskpilot.duckdns.org', 'https://34-67-100-8.sslip.io'],
];

String canonicalServer(String u) {
  final n = u.replaceAll(RegExp(r'/+$'), '').toLowerCase();
  for (final group in serverAliases) {
    if (group.contains(n)) return group.first;
  }
  return n;
}

enum AddOutcome { added, already, refused, unanswered, notPaired }

class AddResult {
  final AddOutcome outcome;
  final String detail;
  const AddResult(this.outcome, [this.detail = '']);

  String describe(String laptop) => switch (outcome) {
        AddOutcome.added => 'Added to $laptop',
        AddOutcome.already => '$laptop already had it (its access is unchanged)',
        AddOutcome.refused => '$laptop refused: $detail',
        AddOutcome.unanswered => '$laptop didn\'t answer. Is it awake, with Lapwing running?',
        AddOutcome.notPaired => 'This phone isn\'t paired with $laptop',
      };
}

/// Asks one laptop to add the browser: a short-lived connection, one sealed `browser.add`, and its answer.
Future<AddResult> addBrowserTo(String deviceId, String token, BrowserCode code,
    {Duration wait = const Duration(seconds: 20)}) async {
  final me = await PhoneIdentity.load();
  final k = await LaptopKeyStore.load(deviceId);
  if (k == null) return const AddResult(AddOutcome.notPaired);
  final keys = await PairKeys.derive(k, deviceId, me.id);
  final answer = Completer<AddResult>();
  final sessionId = 'add-browser-${code.request}';
  late final ControlSocket socket;
  socket = ControlSocket(
    token: token,
    deviceId: deviceId,
    onMessage: (env) async {
      final p = env.payload;
      if (env.type == 'e2ee.reject' && p['to'] == me.id && !answer.isCompleted) {
        answer.complete(const AddResult(AddOutcome.notPaired));
      }
      if (env.type != 'e2ee.msg' || p['to'] != me.id) return;
      try {
        final inner = await keys.openJson(p['c'] as String, 'd2p');
        final ip = ((inner['payload'] as Map?) ?? const {}).cast<String, dynamic>();
        if (ip['request'] != code.request || answer.isCompleted) return;
        if (inner['type'] == 'browser.added') {
          answer.complete(AddResult(ip['already'] == true ? AddOutcome.already : AddOutcome.added));
        } else if (inner['type'] == 'browser.refused') {
          answer.complete(AddResult(AddOutcome.refused, '${ip['error'] ?? 'no reason given'}'));
        }
      } catch (_) {/* tampered, replayed or not for us */}
    },
    onConnection: (_) {},
  );
  try {
    await socket.connect();
    final box = await keys.sealJson({'type': 'browser.add', 'payload': code.payload, 'session_id': sessionId}, 'p2d');
    socket.send(Envelope(type: 'e2ee.msg', payload: {'from': me.id, 'c': box}, sessionId: sessionId));
    return await answer.future.timeout(wait, onTimeout: () => const AddResult(AddOutcome.unanswered));
  } finally {
    socket.close();
  }
}

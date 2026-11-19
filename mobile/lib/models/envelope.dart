import 'dart:convert';

import 'package:uuid/uuid.dart';

/// Mirrors protocol/schemas/envelope.schema.json
class Envelope {
  final String type;
  final String id;
  final int ts;
  final String? sessionId;
  final Map<String, dynamic> payload;

  Envelope({required this.type, Map<String, dynamic>? payload, this.sessionId, String? id, int? ts})
      : payload = payload ?? {},
        id = id ?? const Uuid().v4(),
        ts = ts ?? DateTime.now().millisecondsSinceEpoch;

  static Envelope? tryParse(dynamic raw) {
    try {
      final m = jsonDecode(raw as String) as Map<String, dynamic>;
      if (m['v'] != 1) return null;
      return Envelope(
        type: m['type'] as String,
        id: m['id'] as String? ?? '',
        ts: m['ts'] as int? ?? 0,
        sessionId: m['session_id'] as String?,
        payload: (m['payload'] as Map?)?.cast<String, dynamic>() ?? {},
      );
    } catch (_) {
      return null;
    }
  }

  String encode() => jsonEncode({
        'v': 1,
        'type': type,
        'id': id,
        'ts': ts,
        if (sessionId != null) 'session_id': sessionId,
        'payload': payload,
      });
}

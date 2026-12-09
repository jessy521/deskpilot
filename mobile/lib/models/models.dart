import 'sleep_state.dart';

export 'sleep_state.dart';

class Device {
  final String id;
  final String name;
  final String os;
  final bool online;
  final SleepState sleep;

  Device({required this.id, required this.name, required this.os, required this.online, this.sleep = SleepState.none});

  factory Device.fromJson(Map<String, dynamic> j) => Device(
        id: j['id'] as String,
        name: j['name'] as String,
        os: j['os'] as String? ?? '',
        online: j['online'] as bool? ?? false,
        sleep: SleepState.fromJson(j),
      );
}

/// system = errors (red); info = neutral notes like "encryption is on".
enum Sender { user, agent, system, info }

class ChatMessage {
  final Sender sender;
  String text;
  final DateTime at;
  List<String> options = const []; // tap-able replies offered by the agent
  String? handover; // agent asks the user to take control (reason)

  ChatMessage(this.sender, this.text) : at = DateTime.now();
}

class ToolEvent {
  final String callId;
  final String name;
  final Map<String, dynamic> args;
  final String risk;
  bool? ok;
  String summary = '';

  ToolEvent({required this.callId, required this.name, required this.args, required this.risk});
}

class ApprovalRequest {
  final String callId;
  final String name;
  final Map<String, dynamic> args;
  final String risk;
  final String reason;

  ApprovalRequest.fromPayload(Map<String, dynamic> p)
      : callId = p['call_id'] as String,
        name = p['name'] as String,
        args = (p['args'] as Map?)?.cast<String, dynamic>() ?? {},
        risk = p['risk'] as String? ?? 'high',
        reason = p['reason'] as String? ?? '';
}

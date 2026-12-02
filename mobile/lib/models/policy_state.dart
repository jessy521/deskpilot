/// This phone's permission rules on the laptop (policy.state, see desktop/deskpilot_agent/policy.py).
/// The laptop enforces them; the app only uses them to show what's possible. Hidden folders and apps
/// aren't sent, so they never appear here.
class PolicyState {
  final bool fullAccess;
  final bool paused;
  final String pausedReason;
  final String preset;
  final Map<String, ({String level, bool delete})> folders; // shown path → rule
  final Map<String, ({String level, String name})> apps; // rule key → rule
  final String appsDefault;
  final Map<String, bool> can; // chat, take_over, send_files, watch, shell
  final List<({String id, List<String> changes})> pending;
  final List<String> presets;

  const PolicyState({
    this.fullAccess = true,
    this.paused = false,
    this.pausedReason = '',
    this.preset = 'owner',
    this.folders = const {},
    this.apps = const {},
    this.appsDefault = 'write',
    this.can = const {},
    this.pending = const [],
    this.presets = const ['owner', 'trusted', 'viewer', 'guest'],
  });

  /// Before the laptop says otherwise, nothing is held back (the laptop refuses what isn't allowed anyway).
  static const unknown = PolicyState();

  bool allows(String what) => can[what] ?? true;

  factory PolicyState.fromJson(Map<String, dynamic> p) {
    Map<String, dynamic> map(Object? v) => (v as Map?)?.cast<String, dynamic>() ?? const {};
    return PolicyState(
      fullAccess: p['full_access'] == true,
      paused: p['paused'] == true,
      pausedReason: p['paused_reason'] as String? ?? '',
      preset: p['preset'] as String? ?? 'custom',
      folders: map(p['folders']).map((k, v) => MapEntry(k, (level: '${map(v)['level']}', delete: map(v)['delete'] == true))),
      apps: map(p['apps']).map((k, v) => MapEntry(k, (level: '${map(v)['level']}', name: '${map(v)['name'] ?? ''}'))),
      appsDefault: p['apps_default'] as String? ?? 'write',
      can: map(p['can']).map((k, v) => MapEntry(k, v == true)),
      pending: ((p['pending'] as List?) ?? const [])
          .whereType<Map>()
          .map((r) => (id: '${r['id']}', changes: ((r['changes'] as List?) ?? const []).map((c) => '$c').toList()))
          .toList(),
      presets: ((p['presets'] as List?) ?? const ['owner', 'trusted', 'viewer', 'guest']).map((e) => '$e').toList(),
    );
  }

  static const presetNames = {'owner': 'Full access', 'trusted': 'Trusted', 'viewer': 'View only', 'guest': 'Guest'};
  static const presetHelp = {
    'owner': 'Every folder and app.',
    'trusted': 'Change files in the home folder (no deleting) and use any app. No shell or scripts.',
    'viewer': 'See file names and the screen; no clicking, typing or changing anything.',
    'guest': 'Only Downloads/Lapwing, for files you send. Apps can be seen, not used.',
  };
  static const folderLevels = {'view': 'See names', 'read': 'Read', 'write': 'Change'};
  static const appLevels = {'view': 'See only', 'read': 'Open and read', 'write': 'Use fully', 'none': 'Hidden'};

  String get summary {
    if (paused) return 'Paused';
    if (fullAccess) return 'Full access';
    return presetNames[preset] ?? 'Custom rules';
  }
}

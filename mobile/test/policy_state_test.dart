import 'package:deskpilot/models/policy_state.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('reads the laptop\'s policy.state', () {
    final p = PolicyState.fromJson({
      'version': 3, 'preset': 'custom', 'full_access': false, 'paused': true, 'paused_reason': '5 blocked',
      'folders': {'~/Work': {'level': 'write', 'delete': true}},
      'apps': {'com.spotify.client': {'level': 'write', 'name': 'Spotify'}},
      'apps_default': 'view',
      'can': {'take_over': false, 'send_files': true},
      'pending': [{'id': 'a1', 'changes': ['~/Docs: none → read'], 'at': 1.0}],
      'presets': ['owner', 'guest'],
    });
    expect(p.paused, isTrue);
    expect(p.summary, 'Paused');
    expect(p.folders['~/Work']!.delete, isTrue);
    expect(p.apps['com.spotify.client']!.name, 'Spotify');
    expect(p.allows('take_over'), isFalse);
    expect(p.allows('send_files'), isTrue);
    expect(p.allows('something_new'), isTrue); // unknown: the laptop decides
    expect(p.pending.single.changes.single, contains('read'));
    expect(p.presets, ['owner', 'guest']);
  });

  test('before the laptop says anything, nothing is held back', () {
    expect(PolicyState.unknown.allows('take_over'), isTrue);
    expect(PolicyState.unknown.summary, 'Full access');
  });
}

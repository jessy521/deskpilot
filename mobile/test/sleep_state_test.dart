import 'package:flutter_test/flutter_test.dart';
import 'package:deskpilot/models/sleep_state.dart';

void main() {
  final now = DateTime(2026, 11, 28, 13, 0);
  int ms(DateTime t) => t.millisecondsSinceEpoch;

  test('reads the backend status: asleep since, wake requested', () {
    final s = SleepState.fromJson({
      'online': false,
      'asleep': true,
      'since': ms(DateTime(2026, 11, 28, 12, 56)),
      'wake_at': ms(DateTime(2026, 11, 28, 12, 58)),
    });
    expect(s.asleep, isTrue);
    expect(s.label(now), 'Asleep since 12:56');
    expect(s.waking(now), isTrue);
    expect(s.wakeFailed(now), isFalse);
  });

  test('an awake or offline laptop has no sleep state', () {
    expect(SleepState.fromJson({'online': true, 'asleep': false, 'since': 0, 'wake_at': 0}).asleep, isFalse);
    expect(SleepState.fromJson({'online': false}).asleep, isFalse);
    // old backends send no sleep fields at all
    expect(SleepState.fromJson({'id': 'x', 'online': false}).waking(now), isFalse);
  });

  test('a wake request that the laptop never collected counts as failed', () {
    final asleep = SleepState(asleep: true, since: DateTime(2026, 11, 28, 9));
    final asked = asleep.requested(now);
    expect(asked.waking(now.add(const Duration(minutes: 29))), isTrue);
    expect(asked.wakeFailed(now.add(const Duration(minutes: 31))), isTrue);
    expect(asleep.waking(now), isFalse);
    expect(asleep.wakeFailed(now), isFalse);
  });

  test('says when it went to sleep in words', () {
    expect(SleepState.when(DateTime(2026, 11, 27, 22, 10), now), 'yesterday 22:10');
    expect(SleepState.when(DateTime(2026, 11, 3, 9, 5), now), '3 Nov 09:05');
  });
}

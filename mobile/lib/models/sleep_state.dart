/// What the backend knows about a laptop that went to sleep, and whether a phone asked to wake it.
///
/// A sleeping Mac keeps checking in with the backend for a few seconds every minute or two (more rarely
/// after a long sleep). A wake request waits on the backend until the next check-in, for up to
/// [wakeExpiry]; after that the laptop is probably in deep sleep and needs its lid opened.
class SleepState {
  final bool asleep;
  final DateTime? since; // when it went to sleep
  final DateTime? wakeAt; // when a phone asked to wake it

  static const wakeExpiry = Duration(minutes: 30);
  static const none = SleepState();

  const SleepState({this.asleep = false, this.since, this.wakeAt});

  /// From the backend's `device.status` payload or `GET /api/devices` (unix ms; 0 or missing = none).
  factory SleepState.fromJson(Map<String, dynamic> j) {
    DateTime? at(Object? v) => v is int && v > 0 ? DateTime.fromMillisecondsSinceEpoch(v) : null;
    final asleep = j['asleep'] == true;
    return SleepState(asleep: asleep, since: asleep ? at(j['since']) : null, wakeAt: asleep ? at(j['wake_at']) : null);
  }

  SleepState requested(DateTime now) => SleepState(asleep: asleep, since: since, wakeAt: now);

  /// A wake request is waiting for the laptop's next check-in.
  bool waking(DateTime now) => asleep && wakeAt != null && now.difference(wakeAt!) < wakeExpiry;

  /// A wake request went unanswered: the laptop never checked in.
  bool wakeFailed(DateTime now) => asleep && wakeAt != null && !waking(now);

  /// "Asleep since 12:56", "Asleep since yesterday 22:10", "Asleep since 3 Dec 09:00".
  String label(DateTime now) {
    final s = since;
    if (s == null) return 'Asleep';
    return 'Asleep since ${when(s, now)}';
  }

  static String when(DateTime t, DateTime now) {
    String two(int n) => n.toString().padLeft(2, '0');
    final time = '${two(t.hour)}:${two(t.minute)}';
    final day = DateTime(t.year, t.month, t.day);
    final today = DateTime(now.year, now.month, now.day);
    final days = today.difference(day).inDays;
    if (days == 0) return time;
    if (days == 1) return 'yesterday $time';
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return '${t.day} ${months[t.month - 1]} $time';
  }
}

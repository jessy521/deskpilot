import 'package:deskpilot/features/screen/stream_stats.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const fast = StreamStats(
      fps: 28.4, kbps: 640, width: 1920, height: 1200, pingMs: 64.6, codec: 'H264', decoder: 'VideoToolbox');

  test('summary reads fps, bitrate and ping', () {
    expect(fast.summary, '28 fps · 640 kbps · 65 ms');
    expect(const StreamStats(fps: 30, kbps: 2500, width: 0, height: 0).summary, '30 fps · 2.5 Mbps');
  });

  test('health follows delay and loss, not fps', () {
    expect(fast.health, StreamHealth.good);
    expect(const StreamStats(fps: 2, kbps: 30, width: 1, height: 1, pingMs: 40).health, StreamHealth.good);
    expect(const StreamStats(fps: 30, kbps: 600, width: 1, height: 1, pingMs: 180).health, StreamHealth.fair);
    expect(const StreamStats(fps: 30, kbps: 600, width: 1, height: 1, pingMs: 60, lossPct: 8).health,
        StreamHealth.poor);
  });

  testWidgets('badge shows the summary and expands on tap', (tester) async {
    await tester.pumpWidget(const MaterialApp(home: Scaffold(body: StreamStatsBadge(fast))));
    expect(find.text('28 fps · 640 kbps · 65 ms'), findsOneWidget);
    expect(find.text('1920×1200'), findsNothing);
    await tester.tap(find.byType(StreamStatsBadge));
    await tester.pump();
    expect(find.text('1920×1200'), findsOneWidget);
    expect(find.text('decoder: VideoToolbox'), findsOneWidget);
  });
}

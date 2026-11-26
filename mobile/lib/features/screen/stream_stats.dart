import 'package:flutter/material.dart';

/// How the live screen is doing, from the phone's side: refreshed every ~2 s while video plays.
class StreamStats {
  final double fps;
  final double kbps;
  final int width, height;
  final double? pingMs; // phone ⇄ LiveKit server round trip
  final double lossPct; // packets lost since the previous sample
  final String? codec; // e.g. H264
  final String? decoder; // e.g. VideoToolbox (hardware) or libvpx (software)

  const StreamStats({
    required this.fps,
    required this.kbps,
    required this.width,
    required this.height,
    this.pingMs,
    this.lossPct = 0,
    this.codec,
    this.decoder,
  });

  /// Poor when the delay or loss is high enough to feel it; fps alone isn't a signal (an idle screen sends ~2 fps).
  StreamHealth get health {
    final p = pingMs ?? 0;
    if (p > 250 || lossPct > 5) return StreamHealth.poor;
    if (p > 120 || lossPct > 1) return StreamHealth.fair;
    return StreamHealth.good;
  }

  String get bitrate => kbps >= 1000 ? '${(kbps / 1000).toStringAsFixed(1)} Mbps' : '${kbps.round()} kbps';

  String get summary => [
        '${fps.round()} fps',
        bitrate,
        if (pingMs != null) '${pingMs!.round()} ms',
      ].join(' · ');

  List<String> get details => [
        if (width > 0) '$width×$height',
        if (codec != null) codec!,
        if (decoder != null) 'decoder: $decoder',
        if (pingMs != null) 'ping: ${pingMs!.round()} ms',
        'loss: ${lossPct.toStringAsFixed(lossPct < 1 ? 1 : 0)}%',
      ];
}

enum StreamHealth {
  good(Colors.greenAccent),
  fair(Colors.amberAccent),
  poor(Colors.redAccent);

  final Color color;
  const StreamHealth(this.color);
}

/// Small pill over the video: "28 fps · 0.6 Mbps · 65 ms", coloured by health. Tap for details.
class StreamStatsBadge extends StatefulWidget {
  final StreamStats stats;
  const StreamStatsBadge(this.stats, {super.key});

  @override
  State<StreamStatsBadge> createState() => _StreamStatsBadgeState();
}

class _StreamStatsBadgeState extends State<StreamStatsBadge> {
  bool _open = false;

  @override
  Widget build(BuildContext context) {
    final s = widget.stats;
    const style = TextStyle(color: Colors.white, fontSize: 11, fontFeatures: [FontFeature.tabularFigures()]);
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: () => setState(() => _open = !_open),
      child: Semantics(
        label: 'Stream speed: ${s.summary}',
        button: true,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
          decoration: BoxDecoration(color: Colors.black54, borderRadius: BorderRadius.circular(10)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            Row(mainAxisSize: MainAxisSize.min, children: [
              Container(width: 7, height: 7, decoration: BoxDecoration(color: s.health.color, shape: BoxShape.circle)),
              const SizedBox(width: 6),
              Text(s.summary, style: style),
            ]),
            if (_open)
              for (final d in s.details)
                Padding(padding: const EdgeInsets.only(left: 13, top: 2), child: Text(d, style: style)),
          ]),
        ),
      ),
    );
  }
}

// Renders the app's real screens, at an Android phone's size, with made-up sample data: no account, server or
// computer is involved. design/store/build.py puts them into the store images. Run from mobile/:
//   flutter test --no-pub --update-goldens tool/store_screens_test.dart
// The live video can't play here, so build.py lays a screenshot of a real session over that area.
import 'dart:io';

import 'package:deskpilot/core/api_client.dart';
import 'package:deskpilot/features/approvals/approval_sheet.dart';
import 'package:deskpilot/features/chat/chat_view.dart';
import 'package:deskpilot/features/chat/session_controller.dart';
import 'package:deskpilot/features/chat/session_screen.dart';
import 'package:deskpilot/features/devices/devices_screen.dart';
import 'package:deskpilot/features/permissions/permissions_sheet.dart';
import 'package:deskpilot/models/models.dart';
import 'package:deskpilot/models/policy_state.dart';
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart' show debugDisableShadows;
import 'package:flutter/services.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

class _SampleApi extends ApiClient {
  @override
  String? get token => 'sample';

  @override
  Future<List<Device>> devices() async => [
        Device(id: 'a', name: 'Work MacBook', os: 'macos', online: true),
        Device(id: 'b', name: 'Home PC', os: 'windows', online: true),
        Device(id: 'c', name: 'Studio Mac', os: 'macos', online: false),
      ];
}

final _root = Platform.environment['FLUTTER_ROOT']!;

Future<void> _font(String family, List<String> files) async {
  final l = FontLoader(family);
  for (final f in files) {
    l.addFont(File(f).readAsBytes().then((b) => ByteData.sublistView(b)));
  }
  await l.load();
}

Widget _app(Widget home) {
  final base = ThemeData(colorSchemeSeed: Colors.indigo, brightness: Brightness.dark, useMaterial3: true);
  return ChangeNotifierProvider<ApiClient>(
    create: (_) => _SampleApi(),
    child: MaterialApp(
      debugShowCheckedModeBanner: false,
      theme: base.copyWith(textTheme: base.textTheme.apply(fontFamily: 'Roboto', fontFamilyFallback: ['Emoji', 'Symbols'])),
      home: home,
    ),
  );
}

void main() {
  setUpAll(() async {
    final m = '$_root/bin/cache/artifacts/material_fonts';
    await _font('Roboto', [for (final w in ['Regular', 'Medium', 'Bold']) '$m/Roboto-$w.ttf']);
    await _font('MaterialIcons', ['$m/MaterialIcons-Regular.otf']);
    await _font('monospace', ['/System/Library/Fonts/SFNSMono.ttf']);
    await _font('Emoji', ['/System/Library/Fonts/Apple Color Emoji.ttc']);
    await _font('Symbols', ['/System/Library/Fonts/Supplemental/Arial Unicode.ttf']);
  });

  void phone(WidgetTester t) {
    // no microphone or speech recognition here
    for (final c in ['com.llfbandit.record/messages', 'plugin.csdcorp.com/speech_to_text']) {
      t.binding.defaultBinaryMessenger.setMockMethodCallHandler(MethodChannel(c), (_) async => null);
    }
    FlutterSecureStorage.setMockInitialValues({for (final d in 'abc'.split('')) 'pair:$d': 'AAAA'});
    t.view.physicalSize = const Size(1080, 2160);
    t.view.devicePixelRatio = 2.625;
    addTearDown(t.view.reset);
  }

  Future<void> shot(WidgetTester t, String name) async {
    debugDisableShadows = false; // tests draw shadows as solid outlines
    t.binding.renderViews.first.markNeedsPaint();
    for (final r in t.allRenderObjects) {
      r.markNeedsPaint();
    }
    await t.pump();
    await expectLater(find.byType(MaterialApp), matchesGoldenFile('../build/store_screens/$name.png'));
    debugDisableShadows = true;
  }

  testWidgets('laptops', (t) async {
    phone(t);
    await t.pumpWidget(_app(const DevicesScreen()));
    await t.pumpAndSettle();
    await shot(t, 'laptops');
  });

  Future<SessionController> session(WidgetTester t, {required bool screen, String name = 'Work MacBook'}) async {
    phone(t);
    await t.pumpWidget(_app(SessionScreen(device: Device(id: 'a', name: name, os: '', online: true))));
    await t.pump();
    if (!screen) await t.tap(find.byIcon(Icons.videocam));
    final s = t.element(find.byType(ChatView)).read<SessionController>();
    s.connected = true;
    s.responding = true;
    s.secure = Secure.ready;
    return s;
  }

  ToolEvent done(String name, Map<String, dynamic> args) =>
      ToolEvent(callId: name, name: name, args: args, risk: 'low')..ok = true;

  Future<void> redraw(WidgetTester t, SessionController s) async {
    s.connected = true;
    s.secure = Secure.ready;
    s.setFullScreen(false); // notifies listeners
    for (var i = 0; i < 6; i++) {
      await t.pump(const Duration(milliseconds: 120));
    }
  }

  Future<void> close(WidgetTester t) async {
    await t.pumpWidget(const SizedBox());
    await t.pump(const Duration(seconds: 70)); // let the timers run out
  }

  testWidgets('live', (t) async {
    final s = await session(t, screen: true, name: 'Home PC');
    s.timeline.addAll([
      ChatMessage(Sender.user, 'Set the volume to 30%'),
      done('media', {'action': 'set_volume', 'volume': 30}),
      ChatMessage(Sender.agent, 'Done. The volume is at 30%.'),
    ]);
    await redraw(t, s);
    await shot(t, 'live');
    await close(t);
  });

  const zip = 'zip -j ~/Desktop/invoices-nov.zip ~/Documents/Invoices/2026-11-*.pdf';

  testWidgets('chat', (t) async {
    final s = await session(t, screen: false);
    s.timeline.addAll([
      ChatMessage(Sender.user, 'Find last month’s invoices, zip them, and put them on my desktop.'),
      done('list_dir', {'path': '~/Documents/Invoices'}),
      ChatMessage(Sender.agent, 'I found 4 invoices from November. I’ll zip them now.'),
      done('run_shell', {'command': zip}),
      ChatMessage(Sender.agent, 'Done. **invoices-nov.zip** is on your desktop, with 4 invoices in it.'),
      ChatMessage(Sender.user, 'Now play something calm and set the volume to 30%'),
      done('media', {'action': 'search', 'query': 'calm'}),
      done('media', {'action': 'set_volume', 'volume': 30}),
      ChatMessage(Sender.agent, 'Playing, with the volume at 30%.'),
    ]);
    await redraw(t, s);
    await shot(t, 'chat');
    await close(t);
  });

  testWidgets('approval', (t) async {
    final s = await session(t, screen: false);
    s.timeline.addAll([
      ChatMessage(Sender.user, 'Find last month’s invoices, zip them, and put them on my desktop.'),
      done('list_dir', {'path': '~/Documents/Invoices'}),
      ChatMessage(Sender.agent, 'I found 4 invoices from November. I’ll zip them now.'),
    ]);
    s.agentState = 'waiting_approval';
    await redraw(t, s);
    showApprovalSheet(
        t.element(find.byType(ChatView)),
        ApprovalRequest.fromPayload({
          'call_id': 'c', 'name': 'run_shell', 'risk': 'high', 'reason': 'Agent wants to run run_shell',
          'args': {'command': zip}, //
        }));
    await redraw(t, s);
    await shot(t, 'approval');
    await close(t);
  });

  // The demo video's steps, in order (design/video).
  const ask = 'Zip last month’s invoices and put them on my desktop.';
  testWidgets('video', (t) async {
    final s = await session(t, screen: false);
    await redraw(t, s);
    await t.enterText(find.byType(TextField), ask);
    FocusManager.instance.primaryFocus?.unfocus(); // no blinking cursor
    await redraw(t, s);
    await shot(t, 'video-ask');

    await t.enterText(find.byType(TextField), '');
    FocusManager.instance.primaryFocus?.unfocus();
    s.timeline.addAll([
      ChatMessage(Sender.user, ask),
      done('list_dir', {'path': '~/Documents/Invoices'}),
      ChatMessage(Sender.agent, 'I found 4 invoices from November. I’ll zip them now.'),
    ]);
    s.agentState = 'thinking';
    await redraw(t, s);
    await shot(t, 'video-working');

    s.agentState = 'idle';
    s.timeline.addAll([
      done('run_shell', {'command': zip}),
      ChatMessage(Sender.agent, 'Done. **invoices-nov.zip** is on your desktop, with 4 invoices in it.'),
    ]);
    await redraw(t, s);
    await shot(t, 'video-done');

    s.timeline.removeRange(3, s.timeline.length);
    s.agentState = 'waiting_approval';
    await redraw(t, s);
    showApprovalSheet(
        t.element(find.byType(ChatView)),
        ApprovalRequest.fromPayload({
          'call_id': 'c', 'name': 'run_shell', 'risk': 'high', 'reason': 'Agent wants to run run_shell',
          'args': {'command': zip}, //
        }));
    await redraw(t, s);
    await shot(t, 'video-approve');
    await close(t);
  });

  testWidgets('video live', (t) async {
    final s = await session(t, screen: true);
    await redraw(t, s);
    await shot(t, 'video-live');
    s.timeline.add(ChatMessage(Sender.agent, 'Done. **invoices-nov.zip** is on your desktop, with 4 invoices in it.'));
    await redraw(t, s);
    await shot(t, 'video-live-done');
    await close(t);
  });

  testWidgets('permissions', (t) async {
    final s = await session(t, screen: false);
    s.policy = const PolicyState(
      fullAccess: false,
      preset: 'custom',
      folders: {
        '~/Documents': (level: 'read', delete: false),
        '~/Downloads': (level: 'write', delete: false),
      },
      apps: {'spotify': (level: 'write', name: 'Spotify'), 'mail': (level: 'view', name: 'Mail')},
      appsDefault: 'none',
      can: {'chat': true, 'watch': true, 'take_over': true, 'send_files': true, 'shell': false},
    );
    await redraw(t, s);
    showPermissions(t.element(find.byType(ChatView)), s);
    await redraw(t, s);
    await shot(t, 'permissions');
    await close(t);
  });
}

import 'package:deskpilot/features/approvals/approval_sheet.dart';
import 'package:deskpilot/models/models.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets('in landscape with long code, Approve is still reachable', (tester) async {
    tester.view.physicalSize = const Size(2000, 920); // iPhone landscape, like the full-screen view
    tester.view.devicePixelRatio = 2.5;
    addTearDown(tester.view.reset);

    final code = List.generate(40, (i) => '    line $i of a long program').join('\n');
    final req = ApprovalRequest.fromPayload({
      'call_id': 'c1',
      'name': 'ui_type',
      'risk': 'medium',
      'reason': 'Let Lapwing control Brave Browser for this task (first step: type "def twoSum(nums, target): …")',
      'args': {'id': 'e95', 'replace': true, 'text': code},
    });
    (bool, bool)? result;
    await tester.pumpWidget(MaterialApp(
      home: Builder(
        builder: (context) => TextButton(
          onPressed: () async => result = await showApprovalSheet(context, req),
          child: const Text('open'),
        ),
      ),
    ));
    await tester.tap(find.text('open'));
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Approve')); // scrolls the card; before the fix it couldn't
    await tester.pumpAndSettle();
    await tester.tap(find.text('Approve'));
    await tester.pumpAndSettle();
    expect(result, (true, false));
  });

  testWidgets('the keyboard closes when an approval card opens', (tester) async {
    final focus = FocusNode();
    addTearDown(focus.dispose);
    final req = ApprovalRequest.fromPayload(
        {'call_id': 'c1', 'name': 'screen_click', 'risk': 'medium', 'reason': 'Click Play', 'args': {}});
    late BuildContext ctx;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: Builder(builder: (c) {
        ctx = c;
        return TextField(focusNode: focus, autofocus: true);
      })),
    ));
    await tester.pumpAndSettle();
    expect(focus.hasFocus, isTrue); // the message box has the keyboard
    showApprovalSheet(ctx, req);
    await tester.pumpAndSettle();
    expect(focus.hasFocus, isFalse);
  });
}

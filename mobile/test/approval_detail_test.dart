import 'package:deskpilot/features/approvals/approval_sheet.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('code shows with real line breaks, internal flags hidden', () {
    final d = approvalDetail('ui_type', {'id': 'e95', 'replace': true, 'text': 'def f():\n    return 1'});
    expect(d, 'def f():\n    return 1');
  });

  test('short details go above the main text', () {
    final d = approvalDetail('write_file', {'path': '~/Desktop/a.py', 'content': 'print(1)', 'overwrite': true});
    expect(d, 'path: ~/Desktop/a.py\n\nprint(1)');
  });

  test('a shell command is shown as is', () {
    expect(approvalDetail('run_shell', {'command': 'python3 a.py'}), 'python3 a.py');
  });

  test('no main text: key: value lines', () {
    expect(approvalDetail('screen_click', {'target': 'Play button'}), 'target: Play button');
  });
}

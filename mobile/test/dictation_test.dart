import 'package:deskpilot/features/chat/chat_view.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('revisions of the same phrase continue it', () {
    expect(dictationStartsOver('open notes', 'Open notes and create a new note'), isFalse);
    expect(dictationStartsOver('', 'open notes'), isFalse);
    expect(dictationStartsOver('open notes', ''), isFalse);
  });

  test('a new phrase after a pause starts a new slot', () {
    expect(dictationStartsOver('open notes and create a new note', 'then play some music on Spotify'), isTrue);
    expect(dictationStartsOver('Spotify kholo.', 'aur Kesariya chalao'), isTrue);
  });
}

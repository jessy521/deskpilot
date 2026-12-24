import 'dart:async';
import 'dart:io' show Platform;
import 'dart:math';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/services.dart';
import 'package:flutter_markdown_plus/flutter_markdown_plus.dart';
import 'package:provider/provider.dart';
import 'package:record/record.dart';
import 'package:share_plus/share_plus.dart';
import 'package:speech_to_text/speech_recognition_error.dart';
import 'package:speech_to_text/speech_to_text.dart';

import '../../models/models.dart';
import '../screen/screen_controller.dart';
import 'file_transfer.dart';
import 'session_controller.dart';

/// True when the recogniser's new text isn't a revision of the current phrase but a new phrase
/// (different first word). Revisions keep the first word ("open notes" → "open notes and create").
/// Android keeps one session across a pause and restarts its text for the next phrase.
bool dictationStartsOver(String current, String next) {
  String first(String t) =>
      t.toLowerCase().replaceAll(RegExp(r"[^a-z0-9\u0900-\u097f\u0980-\u09ff' ]"), '').trim().split(' ').first;
  return current.isNotEmpty && next.isNotEmpty && first(current) != first(next);
}

class ChatView extends StatefulWidget {
  const ChatView({super.key});

  @override
  State<ChatView> createState() => _ChatViewState();
}

class _ChatViewState extends State<ChatView> with WidgetsBindingObserver {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  /// Leaving the app ends voice input: the microphone must not stay on in the background.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) _voiceEnded(); // a call or another app may have taken the sound
    if (state != AppLifecycleState.paused && state != AppLifecycleState.hidden) return;
    if (_recording) _stopRecording(context.read<SessionController>()); // keeps what was said so far
    if (_listening) {
      _wantDictation = false;
      _speech.stop();
    }
  }

  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _inputScroll = ScrollController(); // the message box's own scrolling (it shows up to 4 lines)

  // ---- voice input: speech → text in the box; the user reviews, then sends ----
  final _speech = SpeechToText();
  bool _speechReady = false;
  bool _listening = false;
  bool _onDevice = true; // keep audio on the phone; fall back to Apple's online recognition only if needed
  String _before = ''; // text already in the box when dictation started
  int _dictation = 0; // bumped on send: results from an older dictation are ignored

  // AI voice (default, tap): the mic streams audio; at each pause the phrase is sent to the laptop,
  // whose AI (Groq Whisper / Gemini) transcribes it, so words appear phrase by phrase while you talk.
  // On-device dictation (long-press) stays available as a private/offline fallback.
  final _recorder = AudioRecorder();
  bool _recording = false;
  bool _transcribing = false; // phrases still on their way back
  int _secs = 0;
  Timer? _tick;
  StreamSubscription<Uint8List>? _pcmSub;
  final _seg = BytesBuilder(copy: false); // current phrase, 16 kHz mono 16-bit PCM
  bool _segHasSpeech = false;
  int _segLoudMs = 0; // how much of the current sentence was actually loud (a tap or click is ~100 ms)
  bool _heardAny = false;
  DateTime _lastLoud = DateTime(0);
  final List<String?> _parts = []; // finished sentences in order (null = final text on its way)
  int _pending = 0;
  final Map<int, String> _previews = {}; // live text per sentence until its final text arrives
  bool _previewInFlight = false;
  DateTime _lastPreview = DateTime(0);
  static const _maxSecs = 300; // safety cap; otherwise it listens until you tap the mic
  static const _bytesPerSec = 32000; // 16000 samples × 2 bytes

  /// iPhone's built-in recogniser is good, private and word-by-word: use it on tap there, with AI on
  /// long-press as the fallback. Android's is weak, so AI is the tap action and on-device the fallback.
  static final bool _aiFirst = !Platform.isIOS;

  void _send(SessionController s) {
    // The recognizer delivers its final result a moment after it stops; without this, that late result
    // would refill the box after we clear it.
    _dictation++;
    _dictGen++;
    _wantDictation = false;
    if (_listening) {
      _speech.cancel();
      setState(() => _listening = false);
    }
    if (_recording) _discardRecording();
    s.sendText(_input.text);
    _input.clear();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _wantDictation = false;
    _speech.cancel();
    _discardRecording();
    _recorder.dispose();
    _inputScroll.dispose();
    super.dispose();
  }

  void _toast(String msg) => ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 4)));

  // ---- AI voice, streamed phrase by phrase ----
  Future<void> _tapMic(SessionController s) async {
    if (_recording) return _stopRecording(s);
    if (_listening) return _speech.stop();
    if (_transcribing) return;
    if (!s.connected || !s.deviceOnline) {
      _toast('Your laptop isn\'t connected right now.');
      return;
    }
    if (!await _recorder.hasPermission()) {
      _toast('Voice input needs microphone access: allow it for Lapwing in Settings.');
      return;
    }
    final stream = await _recorder.startStream(
      const RecordConfig(encoder: AudioEncoder.pcm16bits, sampleRate: 16000, numChannels: 1),
    );
    HapticFeedback.mediumImpact();
    final id = ++_dictation;
    _before = _input.text.trim().isEmpty ? '' : '${_input.text.trim()} ';
    _parts.clear();
    _pending = 0;
    _previews.clear();
    _previewInFlight = false;
    _seg.clear();
    _segHasSpeech = false;
    _segLoudMs = 0;
    _heardAny = false;
    _secs = 0;
    setState(() => _recording = true);
    _tick = Timer.periodic(const Duration(seconds: 1), (_) {
      setState(() => _secs++);
      if (_secs >= _maxSecs) _stopRecording(s);
    });
    _pcmSub = stream.listen((chunk) => _onPcm(chunk, s, id));
  }

  /// Simple voice-activity detection on the raw audio. While you talk, the sentence so far is re-sent
  /// every ~1.5 s for a live preview (Whisper hears whole words, so nothing gets chopped). A sentence
  /// ends at a real pause and gets one final transcription. Pauses never end the recording: only
  /// tapping the mic does (or the 5-minute cap).
  void _onPcm(Uint8List chunk, SessionController s, int id) {
    if (id != _dictation) return;
    _seg.add(chunk);
    final now = DateTime.now();
    // ByteData handles chunks that don't start on a 2-byte boundary
    final data = ByteData.sublistView(chunk);
    final n = chunk.lengthInBytes ~/ 2;
    var sum = 0.0;
    for (var i = 0; i < n; i++) {
      final v = data.getInt16(i * 2, Endian.little);
      sum += v * v;
    }
    final rms = n == 0 ? 0.0 : sqrt(sum / n);
    final db = 20 * log(max(rms, 1) / 32768) / ln10;
    if (db > -42) {
      _segLoudMs += chunk.lengthInBytes * 1000 ~/ _bytesPerSec;
      if (_segLoudMs >= 500) {
        // at least half a second of sound: real speech, not a tap or a cough
        _heardAny = true;
        _segHasSpeech = true;
      }
      _lastLoud = now;
    }
    // No speech yet in this sentence: keep only ~0.5 s of lead-in. Long silence before a sentence makes
    // Whisper hallucinate (it once looped "P P P" and lost a whole sentence).
    if (!_segHasSpeech && _seg.length > _bytesPerSec) {
      final keep = _seg.takeBytes();
      _seg.add(Uint8List.sublistView(keep, keep.length - _bytesPerSec ~/ 2));
      _segLoudMs = 0; // stray clicks during a long pause shouldn't add up to "speech"
    }
    final segSecs = _seg.length / _bytesPerSec;
    final quietMs = now.difference(_lastLoud).inMilliseconds;
    if ((_segHasSpeech && quietMs > 450 && segSecs > 1.0) || segSecs >= 12.0) {
      _sendPhrase(s, id);
    } else if (_segHasSpeech &&
        segSecs >= 2.0 && // Whisper guesses wildly on very short audio
        !_previewInFlight &&
        now.difference(_lastPreview).inMilliseconds >= 1500) {
      _sendPreview(s, id);
    }
  }

  /// Live preview of the sentence in progress: replaces itself each time, dropped once the sentence ends.
  void _sendPreview(SessionController s, int id) {
    final sentence = _parts.length; // which sentence this preview belongs to
    _previewInFlight = true;
    _lastPreview = DateTime.now();
    final context = _parts.whereType<String>().join(' ');
    s.transcribeVoice(_wav(_seg.toBytes()), mime: 'audio/wav', context: context).then((text) {
      if (id != _dictation || !mounted || (sentence < _parts.length && _parts[sentence] != null)) return;
      _previews[sentence] = text.trim();
      _render();
    }).catchError((_) {/* the final transcription will cover it */}).whenComplete(() => _previewInFlight = false);
  }

  void _sendPhrase(SessionController s, int id) {
    final pcm = _seg.takeBytes();
    final hadSpeech = _segHasSpeech;
    _segHasSpeech = false;
    _segLoudMs = 0;
    _lastPreview = DateTime.now();
    if (!hadSpeech || pcm.length < _bytesPerSec ~/ 4) return; // only silence, or too short to matter
    final idx = _parts.length;
    _parts.add(null); // the preview now belongs to this finished sentence until its final text arrives
    _pending++;
    final context = _parts.whereType<String>().join(' ');
    s.transcribeVoice(_wav(pcm), mime: 'audio/wav', context: context).then((text) {
      if (id != _dictation) return;
      final t = text.trim();
      // an empty final pass (all filtered as noise) shouldn't wipe what the live preview already showed
      _parts[idx] = t.isNotEmpty ? t : (_previews[idx] ?? '');
      _previews.remove(idx);
    }).catchError((Object e) {
      if (id != _dictation) return;
      _parts[idx] = _previews.remove(idx) ?? ''; // keep the live text if the final pass failed
      if (mounted) _toast('Voice failed: ${e.toString().replaceFirst('Exception: ', '')}');
    }).whenComplete(() {
      if (id != _dictation || !mounted) return;
      _pending--;
      _render();
      if (!_recording && _pending == 0) setState(() => _transcribing = false);
    });
  }

  /// Box text = what was there before + finished sentences + the live preview of the current one.
  void _render() {
    final said = [
      for (var i = 0; i <= _parts.length; i++) (i < _parts.length ? _parts[i] : null) ?? _previews[i] ?? '',
    ].where((t) => t.isNotEmpty).join(' ');
    final t = _before + said;
    _setVoiceText(t);
  }

  Future<void> _stopRecording(SessionController s) async {
    if (!_recording) return;
    final id = _dictation;
    _tick?.cancel();
    _tick = null;
    await _recorder.stop();
    await _pcmSub?.cancel();
    _pcmSub = null;
    _sendPhrase(s, id); // the last phrase
    if (!mounted) return;
    _voiceEnded();
    setState(() {
      _recording = false;
      _transcribing = _pending > 0;
    });
    if (!_heardAny) {
      _toast('Didn\'t hear anything. Tap the mic and speak, or long-press for on-device dictation.');
    }
  }

  Future<void> _discardRecording() async {
    _tick?.cancel();
    _tick = null;
    _recording = false;
    _transcribing = false;
    await _pcmSub?.cancel();
    _pcmSub = null;
    try {
      await _recorder.stop();
    } catch (_) {}
    _voiceEnded();
  }

  /// 16-bit mono PCM → WAV file bytes (44-byte header), the simplest format Whisper/Gemini accept.
  static Uint8List _wav(Uint8List pcm, {int rate = 16000}) {
    final h = ByteData(44);
    void str(int o, String v) => [for (var i = 0; i < 4; i++) h.setUint8(o + i, v.codeUnitAt(i))];
    str(0, 'RIFF');
    h.setUint32(4, 36 + pcm.length, Endian.little);
    str(8, 'WAVE');
    str(12, 'fmt ');
    h.setUint32(16, 16, Endian.little);
    h.setUint16(20, 1, Endian.little); // PCM
    h.setUint16(22, 1, Endian.little); // mono
    h.setUint32(24, rate, Endian.little);
    h.setUint32(28, rate * 2, Endian.little);
    h.setUint16(32, 2, Endian.little);
    h.setUint16(34, 16, Endian.little);
    str(36, 'data');
    h.setUint32(40, pcm.length, Endian.little);
    return (BytesBuilder()
          ..add(h.buffer.asUint8List())
          ..add(pcm))
        .takeBytes();
  }

  // ---- built-in recogniser (iPhone tap / Android long-press): keeps going until you tap again ----
  bool _wantDictation = false; // the user hasn't tapped stop yet: restart when the recogniser ends itself
  // One slot per recogniser session. Android delivers a session's final text *after* the session has
  // ended (often after the next one started), so each session keeps writing to its own slot.
  String _dictBase = '';
  final List<String> _dictSlots = [];
  int _dictGen = 0; // bumped when dictation starts again or the message is sent: older slots are dead

  Future<void> _toggleMic() async {
    if (_recording || _transcribing) return;
    if (_listening || _wantDictation) {
      _wantDictation = false;
      await _speech.stop();
      if (mounted) setState(() => _listening = false);
      return;
    }
    if (!_speechReady) {
      _speechReady = await _speech.initialize(onStatus: _onSpeechStatus, onError: _onSpeechError);
      if (!_speechReady) {
        _toast('Voice input needs microphone and speech recognition access: Settings → Lapwing.');
        return;
      }
    }
    _wantDictation = true;
    _dictGen++;
    _dictBase = _input.text.trim().isEmpty ? '' : '${_input.text.trim()} ';
    _dictSlots.clear();
    HapticFeedback.mediumImpact();
    await _startDictationSession();
  }

  /// One recogniser session. iOS ends sessions on its own (about a minute, or after silence), so when
  /// that happens while the user still wants to dictate, we start the next one and keep appending.
  Future<void> _startDictationSession() async {
    if (!_wantDictation || !mounted) return;
    setState(() => _listening = true);
    try {
      await _listen();
    } on PlatformException catch (e) {
      // the phone has no on-device model for this language: fall back once, and say so
      if (_onDevice) {
        _useOnline();
        await _listen();
      } else {
        setState(() => _listening = false);
        _toast('Voice input failed (${e.message ?? e.code}).');
      }
    }
  }

  void _useOnline() {
    _onDevice = false;
    _toast('On-device speech isn\'t available for your language, so online recognition is used.');
  }

  Future<void> _listen() {
    final gen = _dictGen;
    var slot = _dictSlots.length;
    _dictSlots.add('');
    return _speech.listen(
      onResult: (r) {
        if (gen != _dictGen || !mounted) return; // sent, or a new dictation started
        final words = r.recognizedWords.trim();
        // Android keeps one session across a pause but restarts its text for the next phrase.
        // If the text starts over, keep what we had and give the new phrase its own slot.
        if (dictationStartsOver(_dictSlots[slot], words)) {
          slot = _dictSlots.length;
          _dictSlots.add('');
        }
        _dictSlots[slot] = words;
        _renderDictation();
      },
      listenOptions: SpeechListenOptions(
        partialResults: true,
        onDevice: _onDevice,
        listenMode: ListenMode.dictation,
        autoPunctuation: true,
        pauseFor: const Duration(seconds: 30), // pauses don't end dictation; the user taps stop
        listenFor: const Duration(minutes: 5),
      ),
    );
  }

  /// Put voice text in the box and keep its newest words in view: a box you aren't typing in doesn't
  /// follow the cursor by itself, so long dictation used to hide the latest words below the fold.
  void _setVoiceText(String text) {
    _input.value = TextEditingValue(text: text, selection: TextSelection.collapsed(offset: text.length));
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_inputScroll.hasClients) _inputScroll.jumpTo(_inputScroll.position.maxScrollExtent);
    });
  }

  void _renderDictation() {
    final text = _dictBase + _dictSlots.where((t) => t.isNotEmpty).join(' ');
    _setVoiceText(text);
  }

  /// The microphone is off again: bring back the computer's sound. A moment later, because the recogniser
  /// reports that it stopped around the time it switches the phone's audio session off.
  void _voiceEnded() {
    Future.delayed(const Duration(milliseconds: 400), () {
      if (!_wantDictation && !_recording) ScreenController.restoreSound();
    });
  }

  void _onSpeechStatus(String status) {
    if (status == 'done' || status == 'notListening') _voiceEnded();
    if ((status == 'done' || status == 'notListening') && mounted && _listening) {
      setState(() => _listening = false);
      _resumeDictation();
    }
  }

  /// The recogniser stopped by itself (silence, time limit): carry on if the user hasn't tapped stop.
  void _resumeDictation({int delayMs = 400}) {
    if (!_wantDictation) return;
    Future.delayed(Duration(milliseconds: delayMs), () {
      if (_wantDictation && !_listening && mounted) _startDictationSession();
    });
  }

  void _onSpeechError(SpeechRecognitionError e) {
    if (!mounted) return;
    setState(() => _listening = false);
    // silence / nothing recognised: not a real error while dictating continuously, just keep going
    if (e.errorMsg == 'error_no_match' || e.errorMsg == 'error_speech_timeout') {
      _resumeDictation();
      return;
    }
    // Android: the recogniser was restarted while still winding down; give it a moment and carry on
    if (e.errorMsg == 'error_client' || e.errorMsg == 'error_busy' || e.errorMsg == 'error_recognizer_busy') {
      _resumeDictation(delayMs: 900);
      return;
    }
    // the on-device model for this language isn't downloaded: switch to online and keep going
    if (_onDevice && e.errorMsg == 'error_assets_not_installed') {
      _useOnline();
      _resumeDictation();
      return;
    }
    _wantDictation = false;
    _voiceEnded();
    _toast('Voice input stopped (${e.errorMsg}).');
  }

  /// Pick photos/videos or files and send them to the laptop (saved in ~/Downloads/Lapwing there).
  Future<void> _attach(SessionController s) async {
    final media = await showModalBottomSheet<bool>(
      context: context,
      showDragHandle: true,
      builder: (ctx) => SafeArea(
        child: Column(mainAxisSize: MainAxisSize.min, children: [
          ListTile(
              leading: const Icon(Icons.photo_library),
              title: const Text('Photo or video'),
              onTap: () => Navigator.pop(ctx, true)),
          ListTile(
              leading: const Icon(Icons.insert_drive_file),
              title: const Text('File'),
              subtitle: const Text('From Files, iCloud Drive, Downloads…'),
              onTap: () => Navigator.pop(ctx, false)),
        ]),
      ),
    );
    if (media == null) return;
    final picked =
        await FilePicker.platform.pickFiles(type: media ? FileType.media : FileType.any, allowMultiple: true);
    for (final f in picked?.files ?? const <PlatformFile>[]) {
      final path = f.path;
      if (path != null) await s.sendFile(path, f.name); // one after another
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = context.watch<SessionController>();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) _scroll.jumpTo(_scroll.position.maxScrollExtent);
    });

    return Column(children: [
      Expanded(
        // Tap the messages or swipe them down to hide the keyboard (an iPhone keyboard has no hide key).
        child: GestureDetector(
          behavior: HitTestBehavior.translucent,
          onTap: () => FocusManager.instance.primaryFocus?.unfocus(),
          child: ListView.builder(
            controller: _scroll,
            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
            padding: const EdgeInsets.all(12),
            itemCount: s.timeline.length,
            itemBuilder: (_, i) => switch (s.timeline[i]) {
              // reply buttons only on the latest message, so old choices can't be re-sent by accident
              ChatMessage m => _Bubble(m, actionable: i == s.timeline.length - 1 && !s.busy),
              ToolEvent t => _ToolChip(t),
              FileItem f => _FileCard(f),
              _ => const SizedBox.shrink(),
            },
          ),
        ),
      ),
      SafeArea(
        top: false,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(12, 4, 12, 8),
          child: Row(children: [
            IconButton(
              tooltip: 'Send a file to the laptop',
              icon: const Icon(Icons.attach_file),
              // the laptop refuses files where this phone may not save them anyway: don't offer it
              onPressed: s.connected && s.deviceOnline && s.policy.allows('send_files') ? () => _attach(s) : null,
            ),
            Expanded(
              child: TextField(
                controller: _input,
                scrollController: _inputScroll,
                enabled: s.connected && s.deviceOnline,
                minLines: 1,
                maxLines: 4,
                textInputAction: TextInputAction.send,
                onSubmitted: (_) => _send(s),
                decoration: InputDecoration(
                  hintText: _recording
                      ? 'Listening (AI) ${_secs ~/ 60}:${(_secs % 60).toString().padLeft(2, '0')} · tap ■ to stop'
                      : _transcribing
                          ? 'Transcribing…'
                          : _listening || _wantDictation
                              ? 'Listening… tap the mic to stop'
                              : s.busy
                                  ? 'Working… type to add to the task, or tap Stop'
                                  : 'Ask your laptop to do something…',
                  border: const OutlineInputBorder(borderRadius: BorderRadius.all(Radius.circular(24))),
                  contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                  suffixIcon: _transcribing
                      ? const Padding(
                          padding: EdgeInsets.all(14),
                          child: SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)),
                        )
                      : _MicButton(
                          active: _recording || _listening || _wantDictation,
                          recording: _recording,
                          label: _aiFirst ? 'Speak. Hold for on-device dictation' : 'Speak. Hold for AI transcription',
                          // tap: Android → AI, iPhone → built-in; long-press: the other one
                          onTap: s.connected && s.deviceOnline
                              ? (_recording || _aiFirst ? () => _tapMic(s) : _toggleMic)
                              : null,
                          onLongPress: s.connected && s.deviceOnline && !_recording && !_listening
                              ? (_aiFirst ? _toggleMic : () => _tapMic(s))
                              : null,
                        ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            // While the laptop works: an empty box shows Stop; typing turns it back into Send, and the message
            // joins the running task (the agent reads it before its next step).
            ValueListenableBuilder<TextEditingValue>(
              valueListenable: _input,
              builder: (context, value, _) => s.busy && value.text.trim().isEmpty
                  ? IconButton.filled(
                      tooltip: 'Stop',
                      style: IconButton.styleFrom(
                        backgroundColor: Theme.of(context).colorScheme.error,
                        foregroundColor: Theme.of(context).colorScheme.onError,
                      ),
                      icon: const Icon(Icons.stop),
                      onPressed: s.cancel,
                    )
                  : IconButton.filled(
                      tooltip: s.busy ? 'Send (the laptop reads it while it works)' : 'Send',
                      icon: const Icon(Icons.send),
                      onPressed: !s.connected ? null : () => _send(s),
                    ),
            ),
          ]),
        ),
      ),
    ]);
  }
}

class _Bubble extends StatelessWidget {
  final ChatMessage m;
  final bool actionable;
  const _Bubble(this.m, {this.actionable = false});

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final isUser = m.sender == Sender.user;
    final color = switch (m.sender) {
      Sender.user => scheme.primaryContainer,
      Sender.agent => scheme.surfaceContainerHighest,
      Sender.system => scheme.errorContainer,
      Sender.info => Colors.transparent,
    };
    if (m.sender == Sender.info) {
      // neutral note, centered, no bubble
      return Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Center(
          child: Text(m.text,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodySmall?.copyWith(color: scheme.onSurfaceVariant)),
        ),
      );
    }
    final s = context.read<SessionController>();
    final bubble = Container(
      margin: const EdgeInsets.symmetric(vertical: 4),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      constraints: BoxConstraints(maxWidth: MediaQuery.sizeOf(context).width * 0.8),
      decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(16)),
      // the agent writes Markdown (bold, lists, code); render it instead of showing raw ** and *
      child: m.sender == Sender.agent ? _AgentText(m.text) : SelectableText(m.text),
    );
    final extras = <Widget>[
      if (m.handover != null && s.policy.allows('take_over'))
        FilledButton.icon(
          onPressed: s.onTakeControl,
          icon: const Icon(Icons.touch_app),
          label: const Text('Take control'),
        ),
      if (actionable)
        for (final o in m.options) ActionChip(label: Text(o), onPressed: () => s.sendText(o)),
    ];
    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Column(
        crossAxisAlignment: isUser ? CrossAxisAlignment.end : CrossAxisAlignment.start,
        children: [
          if (m.text.isNotEmpty) bubble,
          if (extras.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 4),
              child: Wrap(spacing: 8, runSpacing: 4, children: extras),
            ),
        ],
      ),
    );
  }
}

/// A file going to or coming from the laptop: progress, then where it was saved or a Save/Share button.
class _FileCard extends StatelessWidget {
  final FileItem f;
  const _FileCard(this.f);

  @override
  Widget build(BuildContext context) {
    final scheme = Theme.of(context).colorScheme;
    final status = switch (f.state) {
      FileState.waiting => f.toLaptop ? 'Waiting for the laptop…' : 'Getting ready…',
      FileState.moving => '${(f.progress * 100).round()}% of ${humanSize(f.size)}',
      FileState.done => f.toLaptop ? 'Saved on the laptop: ${f.where ?? "Downloads/Lapwing"}' : humanSize(f.size),
      FileState.failed => f.error ?? 'Failed',
    };
    final card = Container(
      constraints: const BoxConstraints(maxWidth: 320),
      margin: const EdgeInsets.symmetric(vertical: 4),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: f.toLaptop ? scheme.primaryContainer : scheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(14),
      ),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
        Row(children: [
          Icon(f.toLaptop ? Icons.upload_file : Icons.download, size: 20),
          const SizedBox(width: 8),
          Flexible(
              child: Text(f.name,
                  maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600))),
        ]),
        const SizedBox(height: 4),
        Text(status, style: TextStyle(fontSize: 12, color: f.state == FileState.failed ? scheme.error : null)),
        if (f.active) ...[
          const SizedBox(height: 6),
          LinearProgressIndicator(value: f.state == FileState.moving ? f.progress : null),
        ],
        if (!f.toLaptop && f.state == FileState.done && f.where != null)
          Builder(
            builder: (ctx) => TextButton.icon(
              icon: const Icon(Icons.ios_share, size: 18),
              label: const Text('Save / Share'),
              onPressed: () {
                final box = ctx.findRenderObject() as RenderBox?;
                SharePlus.instance.share(ShareParams(
                  files: [XFile(f.where!)],
                  sharePositionOrigin: box == null ? null : box.localToGlobal(Offset.zero) & box.size,
                ));
              },
            ),
          ),
      ]),
    );
    return Align(alignment: f.toLaptop ? Alignment.centerRight : Alignment.centerLeft, child: card);
  }
}

class _ToolChip extends StatelessWidget {
  final ToolEvent t;
  const _ToolChip(this.t);

  @override
  Widget build(BuildContext context) {
    final icon = switch (t.ok) {
      null => const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2)),
      true => const Icon(Icons.check_circle, size: 16, color: Colors.green),
      false => const Icon(Icons.cancel, size: 16, color: Colors.redAccent),
    };
    final label = toolLabel(t);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(children: [
        icon,
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            // details only matter when something went wrong
            t.ok == false && t.summary.isNotEmpty ? '$label · ${t.summary}' : label,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: t.name == 'run_shell'
                ? Theme.of(context).textTheme.bodySmall?.copyWith(fontFamily: 'monospace')
                : Theme.of(context).textTheme.bodySmall,
          ),
        ),
      ]),
    );
  }
}

/// Plain-language line for a tool step ("Read Notes window", "Pressed "Play"", "Notes · script").
String toolLabel(ToolEvent t) {
  final a = t.args;
  String s(String k) => (a[k] ?? '').toString();
  String host(String url) => Uri.tryParse(url)?.host.replaceFirst('www.', '') ?? url;
  String quoted(String text) => '“${text.length > 40 ? '${text.substring(0, 39)}…' : text}”';
  switch (t.name) {
    case 'run_shell':
      return '\$ ${s('command')}';
    case 'open_app':
      return 'Open ${s('name')}';
    case 'open_url':
      return s('browser').isEmpty ? 'Open ${host(s('url'))}' : 'Open ${host(s('url'))} in ${s('browser')}';
    case 'find_app':
      return 'Look for ${quoted(s('query'))}';
    case 'app_control':
      final action = s('action');
      return action == 'list' ? 'Check running apps' : '${action[0].toUpperCase()}${action.substring(1)} ${s('name')}';
    case 'media':
      final app = s('app').isEmpty ? 'Spotify' : s('app');
      return switch (s('action')) {
        'search' => '$app · search ${quoted(s('query'))}',
        'now_playing' => '$app · check what\'s playing',
        'set_volume' => 'Volume ${s('volume')}',
        'play_uri' => '$app · play link',
        final x => '$app · $x',
      };
    case 'run_applescript':
      final m = RegExp(r'tell application (?:id )?"([^"]+)"').firstMatch(s('script'));
      return m == null ? 'AppleScript' : '${m.group(1)} · script';
    case 'open_in_terminal':
      return 'Terminal: ${s('command')}';
    case 'ui_snapshot':
      return s('app').isEmpty ? 'Read the front window' : 'Read ${s('app')} window';
    case 'ui_press':
      final m = RegExp(r'press "(.*)"').firstMatch(t.summary);
      return m == null ? 'Press a button' : 'Pressed ${quoted(m.group(1)!)}';
    case 'ui_type':
      return 'Type ${quoted(s('text'))}${a['submit'] == true ? ' ⏎' : ''}';
    case 'ui_key':
      final mods = (a['mods'] as List?)
              ?.map((m) => switch (m) {
                    'cmd' => '⌘',
                    'shift' => '⇧',
                    'alt' => '⌥',
                    'ctrl' => '⌃',
                    _ => '',
                  })
              .join() ??
          '';
      return 'Press $mods${s('key')}';
    case 'list_dir':
      return 'List ${s('path')}';
    case 'read_file':
      return 'Read ${s('path')}';
    case 'write_file':
      return 'Write ${s('path')}';
    case 'screenshot':
      return 'Screenshot';
    default:
      return t.name;
  }
}

/// Markdown for agent replies, styled to sit inside a chat bubble. Links aren't followed: text from
/// the laptop is untrusted, so we don't open URLs from it with a tap.
class _AgentText extends StatelessWidget {
  final String text;
  const _AgentText(this.text);

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final base = theme.textTheme.bodyMedium!;
    return MarkdownBody(
      data: text,
      selectable: true,
      softLineBreak: true,
      styleSheet: MarkdownStyleSheet.fromTheme(theme).copyWith(
        p: base,
        listBullet: base,
        listIndent: 18,
        blockSpacing: 8,
        h1: theme.textTheme.titleMedium,
        h2: theme.textTheme.titleMedium,
        h3: theme.textTheme.titleSmall,
        code: base.copyWith(
            fontFamily: 'monospace',
            fontSize: base.fontSize! * 0.9,
            backgroundColor: theme.colorScheme.surfaceContainerHigh),
        codeblockDecoration: BoxDecoration(
          color: theme.colorScheme.surfaceContainerHigh,
          borderRadius: BorderRadius.circular(8),
        ),
      ),
    );
  }
}

/// Mic button with both tap and long-press. (An IconButton's tooltip claims the long-press on phones,
/// which is why "hold for the other mode" silently did nothing before.)
class _MicButton extends StatelessWidget {
  final bool active, recording;
  final String label;
  final VoidCallback? onTap, onLongPress;
  const _MicButton({required this.active, required this.recording, required this.label, this.onTap, this.onLongPress});

  @override
  Widget build(BuildContext context) {
    final color = active ? Theme.of(context).colorScheme.error : null;
    return Semantics(
      button: true,
      label: label,
      child: InkResponse(
        onTap: onTap,
        onLongPress: onLongPress == null
            ? null
            : () {
                HapticFeedback.heavyImpact();
                onLongPress!();
              },
        radius: 24,
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Icon(recording ? Icons.stop_circle : (active ? Icons.mic : Icons.mic_none),
              color: onTap == null ? Theme.of(context).disabledColor : color),
        ),
      ),
    );
  }
}

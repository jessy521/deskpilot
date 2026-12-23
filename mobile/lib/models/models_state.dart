/// The AI model the laptop uses (models.state, see desktop/deskpilot_agent/agent/models.py).
class ModelOption {
  final String model; // e.g. gemini/gemini-2.5-flash
  final String label;
  final String note;
  final bool vision; // can see screenshots (needed to click by looking)
  final bool ready; // has a key on the laptop

  const ModelOption({required this.model, required this.label, this.note = '', this.vision = false, this.ready = false});

  factory ModelOption.fromJson(Map<String, dynamic> p) => ModelOption(
        model: p['model'] as String? ?? '',
        label: p['label'] as String? ?? '',
        note: p['note'] as String? ?? '',
        vision: p['vision'] == true,
        ready: p['ready'] == true,
      );
}

class ModelsState {
  final bool known; // false until the laptop has said (an older laptop app never does)
  final String? mainModel;
  final String mainLabel;
  final bool mainVision;
  final bool cloud; // a model with a key is set up (otherwise only the local Ollama fallback)
  final String hint; // how to add a key on the laptop
  final List<ModelOption> options;

  const ModelsState({
    this.known = false,
    this.mainModel,
    this.mainLabel = '',
    this.mainVision = false,
    this.cloud = true,
    this.hint = '',
    this.options = const [],
  });

  static const unknown = ModelsState();

  factory ModelsState.fromJson(Map<String, dynamic> p) {
    final main = (p['main'] as Map?)?.cast<String, dynamic>();
    return ModelsState(
      known: true,
      mainModel: main?['model'] as String?,
      mainLabel: main?['label'] as String? ?? 'None',
      mainVision: main?['vision'] == true,
      cloud: p['cloud'] != false,
      hint: p['hint'] as String? ?? '',
      options: ((p['options'] as List?) ?? const [])
          .whereType<Map>()
          .map((o) => ModelOption.fromJson(o.cast<String, dynamic>()))
          .toList(),
    );
  }
}

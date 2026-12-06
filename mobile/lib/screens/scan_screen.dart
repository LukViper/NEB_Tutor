import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';

import '../services/app_state.dart';
import '../theme/app_theme.dart';

class ScanScreen extends StatefulWidget {
  const ScanScreen({super.key});

  @override
  State<ScanScreen> createState() => _ScanScreenState();
}

class _ScanScreenState extends State<ScanScreen> {
  final _text = TextEditingController();
  final _picker = ImagePicker();
  double? _confidence;
  String? _warning;
  String? _result;
  bool _busy = false;

  Future<void> _pick(ImageSource source) async {
    final file = await _picker.pickImage(source: source, imageQuality: 85);
    if (file == null) return;
    setState(() {
      _busy = true;
      _warning = null;
      _result = null;
    });
    try {
      final ocr = await context.read<AppState>().extractOcr(file.path, file.name);
      setState(() {
        _text.text = ocr['extracted_text']?.toString() ?? '';
        _confidence = (ocr['confidence'] as num?)?.toDouble();
        _warning = ocr['warning']?.toString();
      });
    } catch (e) {
      setState(() => _warning = e.toString());
    } finally {
      setState(() => _busy = false);
    }
  }

  Future<void> _confirm(String action) async {
    if (_text.text.trim().isEmpty) return;
    setState(() => _busy = true);
    try {
      final resp = await context.read<AppState>().confirmOcr(text: _text.text.trim(), action: action);
      final result = resp['result'] as Map<String, dynamic>?;
      setState(() {
        if (resp['mode'] == 'evaluate') {
          _result =
              'Estimated ${result?['estimated_score']} / ${result?['max_marks']}\n'
              '${result?['disclaimer']}\n\n'
              'Model answer:\n${result?['model_answer'] ?? ''}';
        } else {
          _result = result?['reply']?.toString() ?? result.toString();
        }
      });
    } catch (e) {
      setState(() => _result = 'Error: $e');
    } finally {
      setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Text('Scan a question', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w700)),
        const SizedBox(height: 8),
        const Text(
          'Capture or upload a printed question or handwritten answer. '
          'OCR may be imperfect — always confirm and correct the text.',
        ),
        const SizedBox(height: 16),
        Row(
          children: [
            Expanded(
              child: FilledButton.icon(
                onPressed: _busy ? null : () => _pick(ImageSource.camera),
                icon: const Icon(Icons.photo_camera),
                label: const Text('Camera'),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: OutlinedButton.icon(
                onPressed: _busy ? null : () => _pick(ImageSource.gallery),
                icon: const Icon(Icons.photo_library_outlined),
                label: const Text('Gallery'),
              ),
            ),
          ],
        ),
        const SizedBox(height: 16),
        if (_busy) const LinearProgressIndicator(),
        if (_confidence != null)
          Text('OCR confidence: ${(_confidence! * 100).toStringAsFixed(0)}%'),
        if (_warning != null)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(_warning!, style: const TextStyle(color: AppTheme.clay)),
          ),
        const SizedBox(height: 12),
        TextField(
          controller: _text,
          minLines: 5,
          maxLines: 10,
          decoration: const InputDecoration(
            labelText: 'Extracted text (edit if needed)',
            alignLabelWithHint: true,
          ),
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            Expanded(
              child: FilledButton(
                onPressed: _busy ? null : () => _confirm('explain'),
                child: const Text('Explain'),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: OutlinedButton(
                onPressed: _busy ? null : () => _confirm('evaluate'),
                child: const Text('Evaluate'),
              ),
            ),
          ],
        ),
        if (_result != null) ...[
          const SizedBox(height: 16),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(14),
              child: Text(_result!, style: const TextStyle(height: 1.4)),
            ),
          ),
        ],
      ],
    );
  }
}

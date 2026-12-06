// Akku-Bereich der Detailansicht: Zustand, Restlaufzeit, Ladezeit, Rechner, Kapazität.
import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'devices.dart';
import 'widgets.dart';

class BatterySection extends StatefulWidget {
  const BatterySection({super.key, required this.chain});
  final Chain chain;

  @override
  State<BatterySection> createState() => _BatterySectionState();
}

class _BatterySectionState extends State<BatterySection> {
  double _calc = 50; // Helligkeit für den Laufzeit-Rechner

  Chain get chain => widget.chain;

  String _status(Battery b) {
    if (b.charging) {
      return 'Lädt';
    }
    if (b.full) {
      return 'Voll (USB)';
    }
    if (b.usb) {
      return 'USB angeschlossen';
    }
    if (b.low) {
      return 'Akku schwach: Helligkeit begrenzt';
    }
    return 'Akkubetrieb';
  }

  @override
  Widget build(BuildContext context) {
    final s = chain.state!;
    final b = s.battery;
    final theme = Theme.of(context);
    final hasEstimates = b.mah != null;
    final details = [
      '${(b.mv / 1000).toStringAsFixed(2)} V',
      if (b.mah != null && b.capacityMah != null) '${b.mah} / ${b.capacityMah} mAh',
      if (b.ma != null && b.ma != 0) '${b.ma! > 0 ? '+' : ''}${b.ma} mA',
    ].join(' · ');
    final calc = b.runtimeAt(_calc.round());

    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Text('Akku', style: theme.textTheme.titleMedium),
      ListTile(
        leading: BatteryChip(b),
        title: Text(_status(b)),
        subtitle: Text(details),
      ),
      if (b.charging) ...[
        LinearProgressIndicator(value: b.pct / 100, minHeight: 6, borderRadius: BorderRadius.circular(3)),
        ListTile(
          leading: const Icon(Icons.timer_outlined),
          title: Text(b.chargeMin == null ? 'Lädt …' : 'Voll in ca. ${formatDuration(b.chargeMin!)}'),
          subtitle: b.chargeMin == null
              ? null
              : Text('etwa um ${_clock(DateTime.now().add(Duration(minutes: b.chargeMin!)))} Uhr'),
        ),
      ],
      if (hasEstimates) ...[
        ListTile(
          leading: const Icon(Icons.hourglass_bottom),
          title: Text(b.runtimeMin == null
              ? 'Restlaufzeit unbekannt'
              : '${b.usb ? 'Ohne USB hält er' : 'Hält noch'} ca. ${formatDuration(b.runtimeMin!)}'),
          subtitle: Text(s.on
              ? 'mit der aktuellen Einstellung (${s.brightness} %, ${Effect.labels[s.effect.type] ?? s.effect.type})'
              : 'ausgeschaltet, im WLAN erreichbar'),
        ),
        Padding(
          padding: const EdgeInsets.only(left: 72, right: 16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (b.runtimeMaxMin != null) Text('bei 100 % konstant: ca. ${formatDuration(b.runtimeMaxMin!)}'),
            if (b.runtimeOffMin != null)
              Text('ausgeschaltet (WLAN an): ca. ${formatDuration(b.runtimeOffMin!)}'),
            const Text('Über den Taster ganz aus (Deep-Sleep): mehrere Monate'),
          ]),
        ),
        const SizedBox(height: 8),
        ListTile(
          leading: const Icon(Icons.calculate_outlined),
          title: Text('Rechner: bei ${_calc.round()} % ca. ${calc == null ? '–' : formatDuration(calc)}'),
          subtitle: Slider(
            value: _calc,
            min: 5,
            max: 100,
            divisions: 19,
            label: '${_calc.round()} %',
            onChanged: (v) => setState(() => _calc = v),
          ),
        ),
        ListTile(
          leading: const Icon(Icons.battery_std),
          title: const Text('Akkukapazität'),
          subtitle: Text('${b.capacityMah ?? '?'} mAh pro Zelle (steht auf dem Akku), für die Schätzungen'),
          onTap: () => _editCapacity(b.capacityMah ?? 2000),
        ),
      ] else
        const ListTile(
          dense: true,
          title: Text('Restlaufzeit und Ladezeit gibt es ab Firmware 0.2 (Update per WLAN)'),
        ),
    ]);
  }

  static String _clock(DateTime t) =>
      '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

  Future<void> _editCapacity(int current) async {
    const presets = [800, 1000, 1900, 2000, 2400, 2500, 2800];
    final ctrl = TextEditingController(text: '$current');
    final v = await showDialog<int>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Akkukapazität'),
        content: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('mAh einer Zelle, steht auf dem Akku (z. B. eneloop: 1900 bzw. 2500 bei Pro).'),
          const SizedBox(height: 8),
          Wrap(spacing: 6, children: [
            for (final p in presets) ActionChip(label: Text('$p'), onPressed: () => ctrl.text = '$p'),
          ]),
          TextField(
            controller: ctrl,
            keyboardType: TextInputType.number,
            decoration: const InputDecoration(labelText: 'mAh (500–3000)', suffixText: 'mAh'),
          ),
        ]),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Abbrechen')),
          FilledButton(
            onPressed: () {
              final n = int.tryParse(ctrl.text.trim());
              if (n != null && n >= 500 && n <= 3000) {
                Navigator.pop(ctx, n);
              }
            },
            child: const Text('Speichern'),
          ),
        ],
      ),
    );
    if (v == null || v == current) {
      return;
    }
    try {
      await chain.client.setConfig({'capacity_mah': v});
      await chain.refresh();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('Kapazität: $v mAh')));
      }
    } catch (e) {
      if (mounted) {
        showError(context, e);
      }
    }
  }
}
